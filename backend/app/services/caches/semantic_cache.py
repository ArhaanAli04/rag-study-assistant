#semantic cache index so that similar queries can resue previous answers
import json
from typing import Any, Dict, List, Optional, Tuple
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.tracing import NOOP_TRACER, Tracer
logger = setup_logging()

import numpy as np
import redis

from app.retrieval.embeddings import EmbeddingError, EmbeddingService  # the same model as the stored chunks

SEM_CACHE_KEY_PREFIX = "semantic_cache"


def _cache_key(user_id: int) -> str:
    # One Redis key per user makes cross-user reads impossible by construction and
    # gives each user their own eviction budget (G6).
    return f"{SEM_CACHE_KEY_PREFIX}:{user_id}"


def _to_json_safe(obj):
    """
    Recursively convert numpy / non-serializable types into plain Python
    so json.dumps works.
    """
    import numpy as np

    if isinstance(obj, dict):
        return {k: _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_json_safe(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_to_json_safe(v) for v in obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, (np.float32, np.float64)):
        return float(obj)
    if isinstance(obj, (np.int32, np.int64)):
        return int(obj)
    return obj

class SemanticCache:
    """
    Very simple semantic cache stored as one list per user in Redis.
    Not production-grade, but enough to demonstrate the idea.
    """

    def __init__(
        self,
        embedding_service: EmbeddingService,
        redis_client: Optional[redis.Redis] = None,
        tracer: Tracer = NOOP_TRACER,
    ) -> None:
        self.r = redis_client if redis_client is not None else redis.from_url(settings.semantic_cache_redis_url)
        self.embedding_service = embedding_service
        # Day 23: lookups are traced (the chat's, from the container); store() is traced by the chat
        # pipeline itself, because it runs inside the SSE stream, where no span is current.
        self.tracer = tracer

    def _load_entries(self, user_id: int) -> List[Dict[str, Any]]:
        val = self.r.get(_cache_key(user_id))
        if not val:
            return []
        try:
            return json.loads(val)
        except (json.JSONDecodeError, UnicodeDecodeError):
            logger.warning("Semantic cache for user %s is corrupt; ignoring it", user_id)
            return []

    def _save_entries(self, user_id: int, entries: List[Dict[str, Any]]) -> None:
        safe_entries = _to_json_safe(entries)
        self.r.set(_cache_key(user_id), json.dumps(safe_entries))

    def clear_user(self, user_id: int) -> None:
        """Drop every cached answer of ``user_id`` (account deletion; ids can be reused)."""
        self.r.delete(_cache_key(user_id))

    def lookup(
        self,
        query: str,
        user_id: int,
        user_doc_version: int,
        mode: str,
        scope_key: str,
        threshold: float = 0.92,
    ) -> Optional[Dict[str, Any]]:
        """``scope_key`` (Day 18) names what the answer was built from: the document scope plus a
        hash of the project's instructions. Entries match it exactly, so an answer from project A
        (or from before its instructions changed) is never replayed elsewhere; entries written
        before Day 18 have no scope and never match."""
        with self.tracer.span("semantic_cache.lookup", metadata={"threshold": threshold}) as span:
            hit, stored, compared, best_sim = self._lookup(query, user_id, user_doc_version, mode, scope_key, threshold)
            # stored vs compared shows a scope / doc_version / mode mismatch (CO5's "silent scope miss").
            span.update(output={
                "hit": hit is not None,
                "entries_stored": stored,
                "entries_compared": compared,
                "best_similarity": round(best_sim, 4) if best_sim is not None else None,
            })
        return hit

    def _lookup(
        self,
        query: str,
        user_id: int,
        user_doc_version: int,
        mode: str,
        scope_key: str,
        threshold: float,
    ) -> Tuple[Optional[Dict[str, Any]], int, int, Optional[float]]:
        """(the cached answer or None, the user's stored entries, entries compared, best similarity or
        None if nothing was compared)."""
        entries = self._load_entries(user_id)
        # The user_id check is a backstop in case an entry ever lands under the wrong key.
        # doc_version is compared exactly: version 0 is a real version, not "no filter".
        relevant_entries = [e for e in entries
                            if e.get("user_id") == user_id
                            and e.get("doc_version") == user_doc_version
                            and e.get("mode") == mode
                            and e.get("scope") == scope_key]

        if not relevant_entries:
            return None, len(entries), 0, None

        try:
            q_emb = np.array(self.embedding_service.embed_texts([query])[0])
        except EmbeddingError:
            # A cache is an optimization: when it can't compare, it misses and the chat answers anyway.
            logger.warning("Semantic cache lookup skipped: query embedding failed (user_id=%s)", user_id)
            return None, len(entries), 0, None
        best_sim = -1.0
        best_entry = None
        for e in relevant_entries:
            emb = np.array(e["embedding"])
            # cosine similarity
            num = float(np.dot(q_emb, emb))
            denom = float(np.linalg.norm(q_emb) * np.linalg.norm(emb) + 1e-8)
            sim = num / denom
            if sim > best_sim:
                best_sim = sim
                best_entry = e
        if best_sim >= threshold:
            logger.info("CACHE HIT: user_id=%s query='%s', score=%.3f, mode=%s", user_id, query[:50], best_sim, mode)
            return best_entry["value"], len(entries), len(relevant_entries), best_sim
        logger.info("CACHE MISS: user_id=%s query='%s', mode=%s", user_id, query[:50], mode)
        return None, len(entries), len(relevant_entries), best_sim


    def store(
        self,
        query: str,
        value: Dict[str, Any],
        user_id: int,
        user_doc_version: int,
        mode: str,
        scope_key: str,
        max_entries: int = 64,
    ) -> None:
        try:
            q_emb = self.embedding_service.embed_texts([query])[0]
        except EmbeddingError:
            # Called after the answer has streamed: failing here would only break the stream's end.
            logger.warning("Semantic cache store skipped: query embedding failed (user_id=%s)", user_id)
            return
        entries = self._load_entries(user_id)
        safe_value = _to_json_safe(value)

        safe_value["doc_version"] = user_doc_version
        safe_value["mode"] = mode
        entries.append({
            "query": query,
            "embedding": list(map(float, q_emb)),
            "value": safe_value,
            "user_id": user_id,
            "doc_version": user_doc_version,
            "mode": mode,
            "scope": scope_key,
        })
        if len(entries) > max_entries:
            entries = entries[-max_entries:]
        self._save_entries(user_id, entries)
