
import logging
import threading
from typing import Any, Dict, List, Optional, Protocol, Tuple

import numpy as np

from app.core.tracing import NOOP_TRACER, Tracer
from app.db.scope import DocumentScope
from app.retrieval import confidence as conf
from app.retrieval.embeddings import EmbeddingError
from app.retrieval.pg_chunk_search import Candidates
from app.retrieval.query_preprocessor import (
    preprocess_query_for_vector,
    preprocess_query_for_keyword,
)
from app.retrieval.reranker import Reranker, in_score_order
from app.retrieval.web.search_client import WEB_SEARCH_ERRORS, WebSearchClient
from app.retrieval.web.scraper import fetch_and_extract_text
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.trace_views import chunk_views

# A child of the app logger reuses its handlers; calling setup_logging() again would duplicate every line.
logger = logging.getLogger("rag_assistant.retrieval")

L1_CACHE_MAX_ENTRIES = 256

# How much each half counts in the fused score (R4, Day 29). Measured against 0.6 / 0.4, vector search alone and
# Reciprocal Rank Fusion: ts_rank_cd has no IDF, so its first place is wrong far more often than the vector half's,
# and rank fusion gives both the same say (docs/briefs/day29.md).
FUSION_VECTOR_WEIGHT = 0.8
FUSION_KEYWORD_WEIGHT = 0.2


def on_document_scale(cosine: float, document_cosines: List[float]) -> float:
    """A web chunk's cosine, min-max normalized like the documents' own, so it can equal the best of them but not
    beat it. Without documents to compare with, the cosine itself."""
    if not document_cosines:
        return max(cosine, 0.0)
    low, high = min(document_cosines), max(document_cosines)
    if high == low:
        return 1.0 if cosine >= high else 0.0
    return min(max((cosine - low) / (high - low), 0.0), 1.0)


def with_web_share(candidates: List[Dict[str, Any]], places: int) -> List[Dict[str, Any]]:
    """The best ``places`` candidates with at most two web chunks in every five: several chunks of one web page can
    all be closer to the question than a document that answers it."""
    web_left = places * 2 // 5
    served: List[Dict[str, Any]] = []
    for candidate in candidates:
        if candidate["metadata"].get("source_type") == "web":
            if web_left == 0:
                continue
            web_left -= 1
        served.append(candidate)
        if len(served) == places:
            break
    return served


# Shapes of the Redis caches the app injects (services/caches/); declared here so retrieval never
# imports the services layer above it.
class QueryResultCache(Protocol):
    def get(self, user_id: str | None, query: str, doc_version: int) -> Optional[Any]: ...

    def set(self, user_id: str | None, query: str, doc_version: int, result: Any) -> None: ...


class WebResultCache(Protocol):
    def get(self, query: str) -> Optional[List[Dict[str, Any]]]: ...

    def set(self, query: str, results: List[Dict[str, Any]]) -> None: ...


class TextEmbedder(Protocol):
    def embed_texts(self, texts: List[str]) -> np.ndarray: ...


class ChunkSearch(Protocol):
    """The user's chunks as two candidate lists (Day 15: PgChunkSearch over document_chunks)."""

    def search(
        self, query_embedding: np.ndarray | None, keyword_query: str, user_id: str, top_k: int,
        scope: DocumentScope,
    ) -> Candidates: ...

    def vector_only(
        self, query_embedding: np.ndarray, user_id: str, top_k: int, metadata_filter: Dict[str, Any] | None = None
    ) -> List[Dict[str, Any]]: ...


class RetrievalService:
    def __init__(
        self,
        embedding_service: TextEmbedder,
        chunk_search: ChunkSearch,
        query_cache: QueryResultCache,
        web_cache: WebResultCache,
        web_search_enabled: bool = True,
        l1_cache_enabled: bool = True,
        vector_weight: float = FUSION_VECTOR_WEIGHT,
        keyword_weight: float = FUSION_KEYWORD_WEIGHT,
        tracer: Tracer = NOOP_TRACER,
        reranker: Optional[Reranker] = None,
    ) -> None:
        self.embedding_service = embedding_service
        self.chunk_search = chunk_search
        self.query_cache = query_cache
        self.web_cache = web_cache
        # Day 28 (R1). Used once per chat turn by assemble_context; None = the fusion order is served.
        self.reranker = reranker
        # The retrieval eval (E4) turns web search and the L1 cache off: web results have no relevance
        # labels, and an L1 hit would replay another configuration's ranking.
        self.web_search_enabled = web_search_enabled
        self.l1_cache_enabled = l1_cache_enabled
        self.vector_weight = vector_weight
        self.keyword_weight = keyword_weight
        # Day 23 (O1). The eval builds this without one: its runs are never traced.
        self.tracer = tracer
        # web search client (lazy init)
        self.web_client: Optional[WebSearchClient] = None
        self.compressor = SimpleContextCompressor()
        # Per instance: a class-level dict was shared by every RetrievalService in the process.
        # Keyed on every input that changes the result: include_web too, or a documents-only call
        # (concept maps, Day 17) could replay a ranking that contains web chunks, and vice versa;
        # and the document scope (Day 18), or a project chat could replay another project's ranking;
        # and how many results were asked for (Day 28), or a project map's 15 results could be replayed to a
        # chat that asked for 5 with the same words. Rankings by the model are never in here.
        self._l1_cache: Dict[Tuple[str, str, int, bool, str, int, int], Dict[str, Any]] = {}
        # Requests and a question's parts run in threads. A lookup is one dict read; storing and purging also
        # iterate, which fails if another thread adds an entry meanwhile.
        self._l1_lock = threading.Lock()

    def _embed_texts(self, texts: List[str]) -> np.ndarray:
        """The same embedding model as the stored chunks, so local and web scores are comparable."""
        return self.embedding_service.embed_texts(texts)

    # -------- L1 exact-match cache (per process) --------
    def l1_cache_lookup(
        self,
        user_id: str,
        query: str,
        doc_version: int,
        scope: DocumentScope,
        *,
        top_k: int,
        rerank_top_k: int,
        include_web: bool = True,
    ) -> Optional[Dict[str, Any]]:
        return self._l1_cache.get((user_id, query, doc_version, include_web, scope.cache_key, top_k, rerank_top_k))

    def l1_cache_store(
        self,
        user_id: str,
        query: str,
        doc_version: int,
        scope: DocumentScope,
        value: Dict[str, Any],
        *,
        top_k: int,
        rerank_top_k: int,
        include_web: bool = True,
    ) -> None:
        key = (user_id, query, doc_version, include_web, scope.cache_key, top_k, rerank_top_k)
        with self._l1_lock:
            self._l1_cache[key] = value
            if len(self._l1_cache) > L1_CACHE_MAX_ENTRIES:
                # naive eviction: pop oldest
                self._l1_cache.pop(next(iter(self._l1_cache)))

    def l1_cache_purge_user(self, user_id: str) -> int:
        """Drop the user's L1 entries (account deletion); returns how many were removed."""
        with self._l1_lock:
            stale = [key for key in self._l1_cache if key[0] == user_id]
            for key in stale:
                del self._l1_cache[key]
        return len(stale)

    # -------- semantic_search: the vector half alone (POST /search) --------
    def semantic_search(
        self,
        query: str,
        user_id: str,
        top_k: int = 5,
        metadata_filter: Dict[str, Any] | None = None,
        doc_version: int = 0,
    ) -> List[Dict[str, Any]]:
        """Cosine-scored results (higher = closer; FAISS's raw distances until Day 15, B8 residual)."""
        cached = self.query_cache.get(user_id, query, doc_version)
        if cached is not None:
            return cached
        query_embedding = self._embed_texts([query])[0]
        results = self.chunk_search.vector_only(query_embedding, user_id, top_k, metadata_filter)
        self.query_cache.set(user_id, query, doc_version, results)
        return results

    def get_web_chunks(
        self,
        query: str,
        max_results: int = 5,
        chunk_size: int = 500,
        overlap: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Runs web search, filters to credible domains, optionally scrapes,
        chunks content, and returns:
        [{"text": ..., "metadata": {...}, "embedding": [...]}, ...]

        Nothing when web search is off — checked here, not only in hybrid_retrieve, because a
        web-only concept map calls this directly (WEB_SEARCH_ENABLED=false must mean no web call).
        """
        if not self.web_search_enabled:
            return []
        # 1) Redis cache for web search results (without embeddings)
        cached = self.web_cache.get(query)
        if cached is not None:
            # Re-embed on the fly to avoid storing vectors in Redis
            texts = [c["text"] for c in cached]
            embeddings = self._embed_texts(texts)
            chunks: List[Dict[str, Any]] = []
            for base, emb in zip(cached, embeddings):
                chunks.append(
                    {
                        "text": base["text"],
                        "metadata": base["metadata"],
                        "embedding": emb,
                    }
                )
            return chunks

        # 2) Call Tavily (or SerpAPI via WebSearchClient)
        if self.web_client is None:
            self.web_client = WebSearchClient()
        results = self.web_client.search(query, max_results=max_results)

        # 3) Ensure we have decent text; optionally scrape with BeautifulSoup
        clean_results: List[Dict[str, Any]] = []
        for r in results:
            content = r.get("content") or ""
            if len(content) < 300:
                extra = fetch_and_extract_text(r["url"])
                if extra:
                    content = extra
            clean_results.append(
                {
                    "url": r["url"],
                    "title": r.get("title", ""),
                    "content": content,
                }
            )

        # 4) Chunk content
        raw_chunks: List[Dict[str, Any]] = []
        for res in clean_results:
            text = res["content"]
            if not text:
                continue
            start = 0
            while start < len(text):
                end = start + chunk_size
                chunk_text = text[start:end]
                if not chunk_text.strip():
                    break
                meta = {
                    "source_type": "web",
                    "url": res["url"],
                    "title": res["title"],
                    "offset_start": start,
                    "offset_end": end,
                }
                raw_chunks.append({"text": chunk_text, "metadata": meta})
                start = end - overlap

        # 5) Embed
        embeddings = self._embed_texts([c["text"] for c in raw_chunks])
        chunks: List[Dict[str, Any]] = []
        for c, emb in zip(raw_chunks, embeddings):
            chunks.append(
                {
                    "text": c["text"],
                    "metadata": c["metadata"],
                    "embedding": emb,
                }
            )

        # 6) Cache light version (without embeddings) with 1h TTL
        light_chunks = [
            {"text": c["text"], "metadata": c["metadata"]}
            for c in chunks
        ]
        self.web_cache.set(query, light_chunks)

        return chunks

    # -------- Hybrid retrieval + confidence + web fallback + rerank --------
    def hybrid_retrieve(
        self,
        query: str,
        user_id: str,
        doc_version: int,
        *,
        scope: DocumentScope,
        top_k: int = 8,
        rerank_top_k: int = 5,
        include_web: bool = True,
    ) -> Dict[str, Any]:
        """
        Full retrieval pipeline for chat:
        - L1 exact cache
        - Vector (pgvector) + keyword (Postgres full-text) hybrid
        - Confidence scoring
        - Optional web fallback flag
        - The best ``rerank_top_k`` in fusion order (``results``), and the whole pool (``all_candidates``)

        include_web=False skips web search for this call even when the service has it on: a
        documents-only concept map would otherwise pay for a Tavily search and embed every web chunk
        (free-tier quota, counted per text) only to discard them.

        ``scope`` (required, Day 18) says which of the user's documents may be searched: all of them
        (eval, a concept map in no project), the unassigned ones (a chat outside any project) or one
        project's (a project chat, map or quiz, Day 20). Required on purpose: a forgotten scope would silently widen a project chat.
        """

        # 1. L1 exact-match cache
        with self.tracer.span("l1_cache") as l1_span:
            cached = (
                self.l1_cache_lookup(
                    user_id, query, doc_version, scope,
                    top_k=top_k, rerank_top_k=rerank_top_k, include_web=include_web,
                ) if self.l1_cache_enabled else None
            )
            l1_span.update(output={"hit": cached is not None, "enabled": self.l1_cache_enabled})
        if cached is not None:
            return {**cached, "from_l1_cache": True}

        # 2. Preprocess queries
        vec_query = preprocess_query_for_vector(query)
        kw_query = preprocess_query_for_keyword(query)

        # 3–4. Vector (cosine similarity) and keyword (ts_rank_cd) candidates, both higher = better
        # and both filtered to this user inside the query (I1), in one database session (CO6).
        # A failed query embedding (a Gemini outage or quota) degrades to keyword-only search for this
        # query instead of failing the chat; the answer is still grounded in what keyword search finds.
        with self.tracer.span("embed_query", as_type="embedding") as embed_span:
            try:
                query_embedding: Optional[np.ndarray] = self._embed_texts([vec_query])[0]
            except EmbeddingError:
                logger.warning("Query embedding failed; keyword-only retrieval for this query", exc_info=True)
                query_embedding = None
                embed_span.update(level="WARNING", status_message="embedding failed: keyword-only search")
        candidates = self.chunk_search.search(query_embedding, kw_query, user_id, top_k, scope)
        vector_results = candidates.vector
        keyword_results = candidates.keyword
        signals = conf.signals_from([r["score"] for r in vector_results], [r["score"] for r in keyword_results])

        # 5–8. Fusion and confidence (in their own method so the span covers exactly them).
        with self.tracer.span(
            "fusion", metadata={"vector_weight": self.vector_weight, "keyword_weight": self.keyword_weight},
        ) as fusion_span:
            combined_list, force_web = self._fuse(query, vector_results, keyword_results, top_k, rerank_top_k)
            # Day 26 (B2, Decision 7A): the fitted score from the raw signals of the user's documents. The
            # keyword / example heuristic only decides how many web results to ask for.
            confidence = conf.score_from_signals(signals)
            fallback_used = force_web or confidence < conf.WEB_FALLBACK_BELOW
            fusion_span.update(
                output=chunk_views(combined_list, self.tracer),
                metadata={
                    "vector_candidates": len(vector_results),
                    "keyword_candidates": len(keyword_results),
                    "fused": len(combined_list),
                    "confidence": round(confidence, 2),
                    "web_fallback": fallback_used,
                    "signals": {k: round(v, 4) for k, v in signals.as_dict().items()},
                },
            )

        # 9. Build candidates from local results
        candidates: List[Dict[str, Any]] = []
        for c in combined_list:
            candidates.append(
                {
                    "text": c["text"],
                    "metadata": c["metadata"],
                    "score": c["hybrid_score"],
                }
            )

        # 9.5. Add web chunks (if fallback or always-on)
        web_chunks: List[Dict[str, Any]] = []
        # What the web step did, in the payload: Day 26's web eval saw no web chunk for 6 questions and
        # nothing said whether Tavily failed or returned nothing usable (the failure was swallowed unlogged).
        web_search: Dict[str, Any] = {"ran": False, "chunks": 0, "error": None}
        if self.web_search_enabled and include_web:
            with self.tracer.span("web_search", as_type="retriever") as web_span:
                requested = 3 if fallback_used else 2
                web_search["ran"] = True
                try:
                    web_chunks = self.get_web_chunks(query, max_results=requested)
                except (*WEB_SEARCH_ERRORS, EmbeddingError) as exc:
                    # Web results are optional: the turn goes on with the documents alone, but says so.
                    web_chunks = []
                    web_search["error"] = type(exc).__name__
                    logger.warning("Web search failed (%s); continuing without web results", type(exc).__name__)
                    web_span.update(level="WARNING", status_message=f"web search failed: {type(exc).__name__}")
                web_search["chunks"] = len(web_chunks)
                document_cosines = [r["score"] for r in vector_results]
                for wc in web_chunks:
                    # Both embeddings are L2-normalized. Without the question's (its call failed), nothing says how
                    # good a web page is, so it comes after the documents.
                    wc["score"] = 0.0 if query_embedding is None else self.vector_weight * on_document_scale(
                        float(np.dot(query_embedding, wc["embedding"])), document_cosines,
                    )
                web_span.update(
                    output=chunk_views(web_chunks, self.tracer),
                    metadata={"requested_results": requested, "chunks": len(web_chunks)},
                )

        for wc in web_chunks:
            meta = wc["metadata"]
            meta["source_type"] = "web"
            candidates.append(
                {
                    "text": wc["text"],
                    "metadata": meta,
                    "score": wc["score"],
                }
            )

        # 10. Documents and web chunks by score; on a tie the document, which was added first. A chat turn is reranked once, after all its sub-queries
        # (context_assembly.py); nothing else that retrieves is.
        candidates = in_score_order(candidates)
        documents_answer = confidence >= conf.GROUNDING_LOOSE_MIN
        results = with_web_share(candidates, rerank_top_k) if documents_answer else candidates[:rerank_top_k]

        # 10.5 Decision 9: web chunks in the served top 5 and documents below loose → exactly loose, so a turn
        # answered from web pages never drops to "none" and never becomes "strict". Without web chunks in the
        # top 5 (web off, a Tavily failure, out-ranked), the documents' score stands.
        final_confidence, web_only = conf.with_web_pages(confidence, results)

        result_payload: Dict[str, Any] = {
            "query": query,
            "results": results,
            "all_candidates": candidates,  # before compression / parent
            "confidence": final_confidence,
            "document_confidence": confidence,  # before Decision 9: a reranked turn applies it to its own five
            "web_only": web_only,
            "web_search": web_search,
            "signals": signals.as_dict(),
            "fallback_used": fallback_used,
            "web_results": [
                r for r in results if r["metadata"].get("source_type") == "web"
            ],
            
        }

        # A degraded (keyword-only) result isn't cached: the same question should get full retrieval
        # once embeddings work again, not a replay of the degraded ranking until the next upload.
        if self.l1_cache_enabled and query_embedding is not None:
            self.l1_cache_store(
                user_id, query, doc_version, scope, result_payload,
                top_k=top_k, rerank_top_k=rerank_top_k, include_web=include_web,
            )

        return result_payload
    
    def _fuse(
        self,
        query: str,
        vector_results: List[Dict[str, Any]],
        keyword_results: List[Dict[str, Any]],
        top_k: int,
        served_k: int,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Min-max normalize both lists, fuse them with the weights, and run the keyword / example
        heuristic. Returns (fused top-k, force_web). Since Day 26 the heuristic only asks for more web
        results; it no longer touches the confidence score (it halved and capped it at the loose threshold,
        which put five golden items exactly on 30.0)."""
        # 5. Score normalization (min-max per list)
        def normalize_scores(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            if not results:
                return results
            scores = [r["score"] for r in results]
            s_min, s_max = min(scores), max(scores)
            if s_max == s_min:
                for r in results:
                    r["norm_score"] = 1.0
                return results
            for r in results:
                r["norm_score"] = (r["score"] - s_min) / (s_max - s_min)
            return results

        vector_results = normalize_scores(vector_results)
        keyword_results = normalize_scores(keyword_results)

        # 6. Merge hybrid scores
        combined: Dict[str, Dict[str, Any]] = {}

        def add_results(results: List[Dict[str, Any]], kind: str):
            for r in results:
                key = (r["metadata"].get("id"), r["metadata"].get("file_name"), r["metadata"].get("page_num"), r["metadata"].get("chunk_index"))
                if key not in combined:
                    meta = r["metadata"]
                    if "source_type" not in meta:
                        meta["source_type"] = "local"
                    combined[key] = {
                        "text": r.get("text", ""),
                        "metadata": meta,
                        "vector_score": 0.0,
                        "keyword_score": 0.0,
                    }
                if kind == "vector":
                    combined[key]["vector_score"] = r.get("norm_score", 0.0)
                else:
                    combined[key]["keyword_score"] = r.get("norm_score", 0.0)

        add_results(vector_results, "vector")
        add_results(keyword_results, "keyword")

        combined_list: List[Dict[str, Any]] = []
        for item in combined.values():
            vs = item["vector_score"]
            ks = item["keyword_score"]
            final_score = self.vector_weight * vs + self.keyword_weight * ks
            item["hybrid_score"] = final_score
            combined_list.append(item)

        combined_list.sort(key=lambda x: x["hybrid_score"], reverse=True)
        combined_list = combined_list[:top_k]

        # 7. Topic + example heuristic: if no top chunk contains a meaningful query keyword, or the query
        # asks for an example the chunks lack, ask Tavily for more results. Only the ``served_k`` best count: a
        # weak match deep in a 20-chunk pool says nothing about what the answer will be built from.
        likely_served = combined_list[:served_k]
        query_lower = query.lower()
        # crude keyword extraction: words longer than 4 chars
        keywords = [w for w in query_lower.split() if len(w) > 4]

        # Detect if query explicitly needs examples/numbers
        needs_example = any(word in query_lower for word in [
            "example", "numeric", "calculate", "show me", "demonstrate", 
            "instance", "case", "illustration"
        ])

        def chunk_matches(c: Dict[str, Any]) -> bool:
            text = c.get("text", "").lower()
            return any(k in text for k in keywords)

        has_matching_chunk = any(chunk_matches(c) for c in likely_served)
        has_example_in_context = any(
            "example" in c.get("text", "").lower() or 
            "e.g." in c.get("text", "").lower() or
            any(char.isdigit() for char in c.get("text", ""))  # Has numbers
            for c in likely_served
        )

        force_web = bool(keywords and not has_matching_chunk) or (needs_example and not has_example_in_context)
        return combined_list, force_web

    def expand_to_parent_context(
        self,
        top_results: List[Dict[str, Any]],
        all_results: List[Dict[str, Any]],
        max_parents: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        Given top child chunks (top_results) and the full candidate set (all_results),
        group by (document_id, page_num) and return broader context.
        """
        if not top_results:
            return []

        # Collect target (doc_id, page_num) pairs from top results
        targets = set()
        for r in top_results:
            meta = r["metadata"]
            doc_id = meta.get("extra_metadata", {}).get("document_id")
            page = meta.get("page_num")
            if doc_id is not None and page is not None:
                targets.add((doc_id, page))

        parent_map: Dict[tuple, Dict[str, Any]] = {}
        for r in all_results:
            meta = r["metadata"]
            doc_id = meta.get("extra_metadata", {}).get("document_id")
            page = meta.get("page_num")
            key = (doc_id, page)
            if key not in targets:
                continue
            if key not in parent_map:
                parent_map[key] = {
                    "text": "",
                    "metadata": {
                        **meta,
                        "parent_page": page,
                    },
                }
            parent_map[key]["text"] += "\n" + r.get("text", "")

        parents = list(parent_map.values())
        # Limit count
        return parents[:max_parents]
