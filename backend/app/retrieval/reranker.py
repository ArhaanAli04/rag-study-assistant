"""The rerank step's contract and its fallback (R1, Day 28).

The model-backed reranker is `generation/passage_reranker.py`, injected into RetrievalService: retrieval
never imports generation (docs/architecture/layout.md). It only returns an order; this module applies it.
"""
from typing import Any, Dict, List, Optional, Protocol, Sequence

from app.core.tracing import UsageSink


# How long one chat turn may wait for reranking, all its sub-queries together (owner, Day 28: Gemini failed or
# was slower than this on 4 in 10 of the first measurement's calls).
TURN_RERANK_SECONDS = 2.5


class RerankBudget:
    """The reranking time one chat turn has left. Its sub-queries are reranked one after another and share it, so
    a slow first one leaves the others the fusion order instead of a longer wait."""

    def __init__(self, seconds: float = TURN_RERANK_SECONDS) -> None:
        self.remaining = seconds

    def spend(self, seconds: float) -> None:
        self.remaining = max(0.0, self.remaining - seconds)


class RerankError(RuntimeError):
    """No usable ranking (timeout, API or network failure, unreadable reply). The caller keeps the fusion order."""


class Reranker(Protocol):
    def rank(
        self, query: str, passages: Sequence[str], budget: RerankBudget, usage: Optional[UsageSink] = None
    ) -> List[int]:
        """Positions in ``passages``, best first: distinct and in range, but not necessarily all of them.
        Takes its time out of ``budget``. Raises RerankError when it has no ranking to give in time."""
        ...


def in_score_order(candidates: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The candidates by fusion score: what the reranker is given, and what is served without one."""
    ordered = sorted(candidates, key=lambda c: c.get("score", 0.0), reverse=True)
    for candidate in ordered:
        candidate["rerank_score"] = candidate.get("score", 0.0)
    return ordered


def in_ranked_order(candidates: Sequence[Dict[str, Any]], ranking: Sequence[int]) -> List[Dict[str, Any]]:
    """The ranked candidates first, then the ones the model left out, in the order they came in.

    ``rerank_score`` is 1 / position. The model gives an order, not a relevance score, and the compressor
    needs a number to merge several sub-queries' lists: this interleaves them (every list's first, then
    every list's second). ``score`` stays the fusion score.
    """
    ranked = set(ranking)
    order = [*ranking, *(i for i in range(len(candidates)) if i not in ranked)]
    ordered = [candidates[i] for i in order]
    for position, candidate in enumerate(ordered, start=1):
        candidate["rerank_score"] = 1.0 / position
    return ordered
