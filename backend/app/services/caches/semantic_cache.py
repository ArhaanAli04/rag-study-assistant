"""Answers to questions already asked, replayed when the same question starts another chat.

Matching is exact since Day 27: the normalized question, not its embedding. On 80 labelled pairs no similarity
threshold was both safe and useful: "When should I use a GRU instead of an LSTM?" and the reverse question score
0.979, "What is gradient descent?" and its lower-case form 0.861 (eval/results/2026-12-26-cache-threshold.md).
The names stay "semantic" because Day 32 (CO5) brings semantic matching back.
"""
import json
import re
from typing import Any, Dict, List, Optional, Tuple
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.tracing import NOOP_TRACER, Tracer
logger = setup_logging()

import redis

SEM_CACHE_KEY_PREFIX = "semantic_cache"

# A quoted word or phrase: the opening quote starts a word and the closing one ends it, so the primes in f' stay.
_QUOTED = re.compile(r"""(?<!\S)["'“‘«](.+?)["'”’»](?=[?.,;:]*(?:\s|$))""")
_WORD_END = "?.,;:"


def normalize_question(question: str) -> str:
    """The text two questions must share to be the same: case, whitespace, quotes around words and ``?.,;:`` at a
    word's end don't count. Every other symbol does, because in course questions it carries the meaning: C and C#,
    x > 5 and x < 5, 2.5, n!."""
    # str.split() splits on all Unicode whitespace: tabs, newlines, non-breaking spaces.
    text = _QUOTED.sub(r"\1", " ".join(question.casefold().split()))
    # A "word" of punctuation only is what the question is about ("what does :: mean"), so it is kept.
    return " ".join(word.rstrip(_WORD_END) or word for word in text.split())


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
    """One list of answers per user in Redis. The chat uses it for a chat's first question only: the text of a
    follow-up ("why?") doesn't say what it is about."""

    def __init__(
        self,
        redis_client: Optional[redis.Redis] = None,
        tracer: Tracer = NOOP_TRACER,
    ) -> None:
        self.r = redis_client if redis_client is not None else redis.from_url(settings.semantic_cache_redis_url)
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
    ) -> Optional[Dict[str, Any]]:
        """``scope_key`` (Day 18) names what the answer was built from: the document scope plus a
        hash of the project's instructions. Entries match it exactly, so an answer from project A
        (or from before its instructions changed) is never replayed elsewhere; entries written
        before Day 18 have no scope and never match."""
        with self.tracer.span("semantic_cache.lookup", metadata={"match": "exact"}) as span:
            hit, stored, compared = self._lookup(query, user_id, user_doc_version, mode, scope_key)
            # stored vs compared shows a scope / doc_version / mode mismatch (CO5's "silent scope miss").
            span.update(output={
                "hit": hit is not None,
                "entries_stored": stored,
                "entries_compared": compared,
            })
        return hit

    def _lookup(
        self,
        query: str,
        user_id: int,
        user_doc_version: int,
        mode: str,
        scope_key: str,
    ) -> Tuple[Optional[Dict[str, Any]], int, int]:
        """(the cached answer or None, the user's stored entries, entries compared)."""
        entries = self._load_entries(user_id)
        # The user_id check is a backstop in case an entry ever lands under the wrong key.
        # doc_version is compared exactly: version 0 is a real version, not "no filter".
        relevant_entries = [e for e in entries
                            if e.get("user_id") == user_id
                            and e.get("doc_version") == user_doc_version
                            and e.get("mode") == mode
                            and e.get("scope") == scope_key]

        question = normalize_question(query)
        for entry in reversed(relevant_entries):  # newest first
            # Entries written before Day 27 have no "question" and never match.
            if entry.get("question") == question:
                logger.info("CACHE HIT: user_id=%s query='%s', mode=%s", user_id, query[:50], mode)
                return entry["value"], len(entries), len(relevant_entries)
        logger.info("CACHE MISS: user_id=%s query='%s', mode=%s", user_id, query[:50], mode)
        return None, len(entries), len(relevant_entries)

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
        entries = self._load_entries(user_id)
        safe_value = _to_json_safe(value)

        safe_value["doc_version"] = user_doc_version
        safe_value["mode"] = mode
        entries.append({
            "question": normalize_question(query),
            "value": safe_value,
            "user_id": user_id,
            "doc_version": user_doc_version,
            "mode": mode,
            "scope": scope_key,
        })
        if len(entries) > max_entries:
            entries = entries[-max_entries:]
        self._save_entries(user_id, entries)
