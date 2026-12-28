"""The rerank step of a chat turn: its contract, the pool it is given and how its order is applied (R1, Day 28).

A turn is reranked once, over the merged candidates of all its sub-queries, against the student's whole
question. The model-backed reranker is `generation/passage_reranker.py`, injected through RetrievalService:
retrieval never imports generation (docs/architecture/layout.md). It only returns an order.
"""
from typing import Any, Dict, Hashable, List, Optional, Protocol, Sequence, Set

from app.core.tracing import UsageSink


class RerankError(RuntimeError):
    """No usable ranking (timeout, API or network failure, unreadable reply). The caller keeps the fusion order."""


class Reranker(Protocol):
    def rank(self, query: str, passages: Sequence[str], usage: Optional[UsageSink] = None) -> List[int]:
        """Positions in ``passages``, best first: distinct and in range, but not necessarily all of them.
        Raises RerankError when it has no ranking to give within its deadline."""
        ...


def _chunk_key(candidate: Dict[str, Any]) -> Hashable:
    """A document chunk's id; web chunks have none, but a URL and where in the page they start."""
    meta = candidate["metadata"]
    return meta.get("id") or (
        meta.get("url"), meta.get("offset_start"), meta.get("file_name"), meta.get("page_num"), meta.get("chunk_index"),
    )


def in_score_order(candidates: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The candidates by fusion score."""
    ordered = sorted(candidates, key=lambda c: c.get("score", 0.0), reverse=True)
    for candidate in ordered:
        candidate["rerank_score"] = candidate.get("score", 0.0)
    return ordered


def merge_pools(pools: Sequence[Sequence[Dict[str, Any]]], cap: int) -> List[Dict[str, Any]]:
    """One pool for the turn, by fusion score: what the reranker is given, and the fallback order.

    With several sub-queries, each gives its best remaining chunk in turn until ``cap`` are taken, so no part of
    the question is crowded out; a chunk several of them found counts once, with its best score. A single pool is
    kept whole. The chunks are copies: the pools may be the L1 cache's own.
    """
    if len(pools) == 1:
        return in_score_order([dict(c) for c in pools[0]])
    best_score: Dict[Hashable, float] = {}
    for candidate in (c for pool in pools for c in pool):
        key = _chunk_key(candidate)
        best_score[key] = max(best_score.get(key, 0.0), candidate.get("score", 0.0))
    remaining = [iter(pool) for pool in pools]
    taken: Set[Hashable] = set()
    merged: List[Dict[str, Any]] = []
    while remaining and len(merged) < cap:
        for pool in list(remaining):
            candidate = next((c for c in pool if _chunk_key(c) not in taken), None)
            if candidate is None:
                remaining.remove(pool)
                continue
            key = _chunk_key(candidate)
            taken.add(key)
            merged.append({**candidate, "score": best_score[key]})
            if len(merged) == cap:
                break
    return in_score_order(merged)


def in_ranked_order(candidates: Sequence[Dict[str, Any]], ranking: Sequence[int]) -> List[Dict[str, Any]]:
    """The ranked candidates first, then the ones the model left out, in the order they came in.

    ``rerank_score`` is 1 / position: the model gives an order, not a relevance score, and the compressor sorts
    by a number. ``score`` stays the fusion score.
    """
    ranked = set(ranking)
    order = [*ranking, *(i for i in range(len(candidates)) if i not in ranked)]
    ordered = [candidates[i] for i in order]
    for position, candidate in enumerate(ordered, start=1):
        candidate["rerank_score"] = 1.0 / position
    return ordered
