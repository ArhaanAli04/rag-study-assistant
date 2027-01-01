"""Turn a question into the context the model sees: decompose → hybrid retrieve per sub-query, in parallel → rerank the
turn once (when the service has a reranker) → parent-page expansion → compression.

The chat (services/chat_pipeline.py) and the retrieval eval (eval/retrieval/) both call this, so
the eval measures exactly what the chat sends to the model.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.core.tracing import NOOP_TRACER, Tracer
from app.db.scope import DocumentScope
from app.retrieval import confidence as conf
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.reranker import Reranker, RerankError, in_ranked_order, merge_pools
from app.retrieval.retrieval_service import RetrievalService
from app.retrieval.trace_views import chunk_views

# How many chunks a chat turn asks each search for. The only definition: no client can choose it, and the evals and
# the CI gate import it, so a change here is measured (Day 27: the frontend, the route and the eval each had a copy).
# 20 since Day 28: five are still served, but a page one search ranks low can win on both together.
CHAT_TOP_K = 20
RERANK_TOP_K = 5
MAX_PARENT_BLOCKS = 3
# CO2 (Day 29): how many parts of one question are searched at the same time. Each holds a database connection for
# its two queries, from a pool of 10 that all users share.
MAX_PARALLEL_SEARCHES = 3

logger = logging.getLogger("rag_assistant.retrieval")


@dataclass
class TurnRanking:
    """A reranked turn: its whole pool, best first, and what became of the model's ranking."""
    pool: List[Dict[str, Any]]
    model_ranked: bool = False
    failure: Optional[str] = None  # the pool is in fusion order because of it

    @property
    def served(self) -> List[Dict[str, Any]]:
        return self.pool[:RERANK_TOP_K]


@dataclass
class AssembledContext:
    chunks: List[Dict[str, Any]]
    confidence: float
    fallback_used: bool
    sub_queries: List[str] = field(default_factory=list)
    # One entry per sub-query, in order: its raw retrieval signals (confidence.RetrievalSignals).
    signals: List[Dict[str, float]] = field(default_factory=list)
    ranking: Optional[TurnRanking] = None  # None without a reranker


def rerank_turn(reranker: Reranker, query: str, pool: List[Dict[str, Any]], tracer: Tracer) -> TurnRanking:
    """One model call for the turn, with the student's whole question; documents and web pages together. With no
    more candidates than places there is nothing to choose, so none. On failure the fusion order stands."""
    ranking = TurnRanking(pool)
    with tracer.span("rerank") as span:
        if len(pool) > RERANK_TOP_K:
            try:
                ranking = TurnRanking(in_ranked_order(pool, reranker.rank(query, [c["text"] for c in pool])), model_ranked=True)
            except RerankError as exc:
                ranking.failure = str(exc)
                logger.warning("Reranking failed (%s); serving the fusion order", ranking.failure)
                span.update(level="WARNING", status_message=f"rerank failed: {ranking.failure}")
        span.update(
            output=chunk_views(ranking.served, tracer),
            metadata={"candidates": len(pool), "kept": len(ranking.served), "model_ranked": ranking.model_ranked},
        )
    return ranking


def assemble_context(
    retrieval_service: RetrievalService,
    query_decomposer: QueryDecomposer,
    compressor: SimpleContextCompressor,
    query: str,
    user_id: str,
    doc_version: int,
    top_k: int,
    scope: DocumentScope,
    tracer: Tracer = NOOP_TRACER,
) -> AssembledContext:
    """``scope``: which of the user's documents every sub-query may search (Day 18).

    ``tracer`` (Day 23): the chat passes its own, so these steps appear in the chat's trace; the eval
    leaves the no-op default and is never traced."""
    all_context_chunks: List[Dict[str, Any]] = []
    confidence = 0.0
    document_confidence = 0.0
    fallback_used = False
    signals: List[Dict[str, float]] = []
    pools: List[List[Dict[str, Any]]] = []
    served: List[List[Dict[str, Any]]] = []
    with tracer.span("decomposition", input=tracer.content(query)) as span:
        sub_queries = query_decomposer.decompose(query)
        span.update(output=tracer.content(list(sub_queries)), metadata={"sub_queries": len(sub_queries)})

    def retrieve(subq: str) -> Dict[str, Any]:
        with tracer.span("retrieve", as_type="retriever", input=tracer.content(subq)) as span:
            retrieval_result = retrieval_service.hybrid_retrieve(
                query=subq, user_id=user_id, doc_version=doc_version, scope=scope,
                top_k=top_k, rerank_top_k=RERANK_TOP_K,
            )
            child_chunks = retrieval_result["results"]
            span.update(
                output=chunk_views(child_chunks, tracer),
                metadata={
                    "from_l1_cache": bool(retrieval_result.get("from_l1_cache")),
                    "confidence": round(retrieval_result["confidence"], 2),
                    "web_fallback": retrieval_result["fallback_used"],
                    # Decision 9: grounded loose on web pages, not logged as a failed query; findable here.
                    "web_only": bool(retrieval_result.get("web_only")),
                    "signals": retrieval_result["signals"],
                    "results": len(child_chunks),
                },
            )
        return retrieval_result

    if len(sub_queries) > 1:
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_SEARCHES, thread_name_prefix="retrieve") as executor:
            # A thread starts with an empty context: a copy keeps the current trace and the request id. One copy
            # each, because a context can't be entered twice at once.
            searches = [executor.submit(copy_context().run, retrieve, subq) for subq in sub_queries]
            retrieval_results = [search.result() for search in searches]  # in the question's order
    else:
        retrieval_results = [retrieve(subq) for subq in sub_queries]

    for retrieval_result in retrieval_results:
        pools.append(retrieval_result.get("all_candidates", retrieval_result["results"]))
        served.append(retrieval_result["results"])
        confidence = max(confidence, retrieval_result["confidence"])
        signals.append(retrieval_result["signals"])
        fallback_used = fallback_used or retrieval_result["fallback_used"]
        document_confidence = max(document_confidence, retrieval_result.get("document_confidence", 0.0))

    ranking: Optional[TurnRanking] = None
    if retrieval_service.reranker is not None:
        ranking = rerank_turn(retrieval_service.reranker, query, merge_pools(pools, cap=top_k), tracer)
        pools, served = [ranking.pool], [ranking.served]
        confidence, _ = conf.with_web_pages(document_confidence, ranking.served)

    for child_chunks, candidates in zip(served, pools):
        with tracer.span("parent_expansion") as span:
            parent_chunks = retrieval_service.expand_to_parent_context(
                top_results=child_chunks,
                all_results=candidates,
                max_parents=MAX_PARENT_BLOCKS,
            )
            span.update(output=chunk_views(parent_chunks, tracer), metadata={"parents": len(parent_chunks)})
        all_context_chunks.extend(child_chunks + parent_chunks)

    with tracer.span("compression") as span:
        compressed = compressor.compress(all_context_chunks)
        # The only span with passage text: exactly what the model is given (under the content switch).
        span.update(
            output=tracer.content([c.get("text", "") for c in compressed]),
            metadata={"chunks_in": len(all_context_chunks), "chunks_out": len(compressed),
                      "chunks": chunk_views(compressed, tracer)},
        )

    return AssembledContext(
        chunks=compressed,
        confidence=confidence,
        fallback_used=fallback_used,
        sub_queries=list(sub_queries),
        signals=signals,
        ranking=ranking,
    )
