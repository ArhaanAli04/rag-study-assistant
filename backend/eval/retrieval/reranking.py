"""The app's reranker for the evals: the same prompt, parsing and turn deadline, plus an on-disk cache of its
replies, pacing under the free tier and a log of what each call cost.

The model can order the same passages differently on a second call, so a stored reply is what makes a re-run
repeatable. It keeps the latency of the call that produced it, charged to the turn's budget on replay: a reply
that would have come too late counts as a timeout again. A failure is never stored on disk.

``fresh`` ignores the stored replies (and replaces them), so every question is timed anew. Within one run each
prompt is asked once, whatever the outcome: the run's other passes over the same question replay it, failures
too. Until 2026-12-28 they asked again, which hid 9 of 17 failed first tries from the per-turn latency.
"""
import json
import time
from collections import Counter
from dataclasses import asdict, dataclass, replace
from math import ceil
from statistics import fmean
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple

from google import genai
from google.genai import errors as genai_errors

from app.core.tracing import UsageSink
from app.generation.passage_reranker import (
    MIN_CALL_SECONDS,
    NO_TIME_LEFT,
    TIMEOUT,
    GeminiPassageReranker,
    parse_ranking,
)
from app.retrieval.reranker import TURN_RERANK_SECONDS, RerankBudget, RerankError
from eval.generation.answer_cache import ResultCache, cache_key
from eval.retrieval.generate_questions import DailyQuotaExhausted, is_daily_quota
from eval.retrieval.rate_limit import RateLimiter

CACHE_KIND = "rerank"


@dataclass(frozen=True)
class RerankCall:
    seconds: float
    passages: int
    prompt_chars: int
    prompt_tokens: Optional[int] = None
    output_tokens: Optional[int] = None  # the reply plus any thinking: both are billed as output
    failure: Optional[str] = None
    cached: bool = False


class CachedReranker:
    """A Reranker (app/retrieval/reranker.py) for eval runs."""

    def __init__(
        self,
        client: genai.Client,
        model_name: str,
        cache: ResultCache,
        limiter: Optional[RateLimiter] = None,
        clock: Callable[[], float] = time.perf_counter,
        fresh: bool = False,
    ) -> None:
        self.inner = GeminiPassageReranker(client, model_name)
        self.cache = cache
        self.limiter = limiter
        self.fresh = fresh
        self.attempts: List[RerankCall] = []  # every request this run really sent
        self._clock = clock
        self._calls: List[RerankCall] = []
        self._outcomes: Dict[str, Tuple[str, RerankCall]] = {}  # this run's: prompt key → reply, call

    def take_calls(self) -> List[RerankCall]:
        """The calls since the last take, in order: one chat turn's, when taken around one."""
        calls, self._calls = self._calls, []
        return calls

    def rank(
        self, query: str, passages: Sequence[str], budget: RerankBudget, usage: Optional[UsageSink] = None
    ) -> List[int]:
        seconds = budget.remaining
        prompt = self.inner.prompt_text(query, passages)
        if seconds < MIN_CALL_SECONDS:
            self._calls.append(RerankCall(0.0, len(passages), len(prompt), failure=NO_TIME_LEFT))
            raise RerankError(NO_TIME_LEFT)

        key = cache_key({"kind": CACHE_KIND, "model": self.inner.model_name, "prompt": prompt})
        outcome = self._outcomes.get(key) or self._stored(key)
        if outcome is None:
            reply, call = self._ask(key, prompt, len(passages), seconds)
        else:
            reply, call = outcome
            if call.seconds > seconds:
                call = replace(call, seconds=seconds, failure=call.failure or TIMEOUT)
            call = replace(call, cached=True)
        budget.spend(call.seconds)
        self._calls.append(call)
        if call.failure is not None:
            raise RerankError(call.failure)
        return parse_ranking(reply, len(passages))

    def _stored(self, key: str) -> Optional[Tuple[str, RerankCall]]:
        stored = None if self.fresh else self.cache.get(key)
        if stored is None:
            return None
        record = json.loads(stored)
        return record["reply"], RerankCall(**record["call"])

    def _ask(self, key: str, prompt: str, passages: int, seconds: float) -> Tuple[str, RerankCall]:
        if self.limiter is not None:
            self.limiter.acquire()
        sink = UsageSink()
        reply = ""
        failure: Optional[str] = None
        started = self._clock()
        try:
            reply = self.inner.generate(prompt, seconds, sink)
            parse_ranking(reply, passages)
        except RerankError as exc:
            cause = exc.__cause__
            if isinstance(cause, genai_errors.APIError) and is_daily_quota(cause):
                # Not a fallback: the rest of the run would quietly measure the fusion order instead.
                raise DailyQuotaExhausted(f"{self.inner.model_name} daily request quota exhausted") from exc
            failure = str(exc)
        call = RerankCall(
            self._clock() - started, passages, len(prompt),
            prompt_tokens=sink.usage.prompt if sink.usage else None,
            output_tokens=sink.usage.candidates + sink.usage.thoughts if sink.usage else None,
            failure=failure,
        )
        if failure is None:
            stored_call = {k: v for k, v in asdict(call).items() if k not in ("failure", "cached")}
            self.cache.put(key, CACHE_KIND, json.dumps({"reply": reply, "call": stored_call}))
            if call.seconds > seconds:
                call = replace(call, failure=TIMEOUT)
        self._outcomes[key] = (reply, call)
        self.attempts.append(call)
        return reply, call


# ---------- what it cost ----------

class RerankedTurn(Protocol):
    """One question's result: ``rerank_calls`` are its chat turn's, one per sub-query."""
    id: str
    rerank_failure: Optional[str]
    rerank_calls: List[Dict[str, Any]]


def percentile(values: Sequence[float], q: float) -> Optional[float]:
    """Nearest rank: always a value that was measured."""
    ordered = sorted(values)
    return ordered[max(0, ceil(q * len(ordered)) - 1)] if ordered else None


def rerank_summary(rows: Sequence[RerankedTurn], attempts: Sequence[RerankCall]) -> Optional[Dict[str, Any]]:
    """A turn's time is the sum of its sub-queries' calls: they run one after another. It is fully reranked when
    every one of them got a ranking within the turn's budget."""
    turns = {r.id: r.rerank_calls for r in rows if r.rerank_calls}
    if not turns:
        return None
    asked = [c for turn in turns.values() for c in turn if c["failure"] != NO_TIME_LEFT]
    per_turn = [sum(c["seconds"] for c in turn) for turn in turns.values()]
    per_call = [c["seconds"] for c in asked]
    incomplete = [i for i, turn in turns.items() if any(c["failure"] for c in turn)]
    prompt_tokens = [c["prompt_tokens"] for c in asked if c["prompt_tokens"] is not None]
    output_tokens = [c["output_tokens"] for c in asked if c["output_tokens"] is not None]
    single = [i for i, turn in turns.items() if len(turn) == 1]
    return {
        "budget_seconds": TURN_RERANK_SECONDS,
        "turns": len(turns), "max_calls_per_turn": max(len(t) for t in turns.values()),
        "fully_reranked": len(turns) - len(incomplete),
        "fully_reranked_share": 1 - len(incomplete) / len(turns),
        "single_query_turns": len(single),
        "single_query_fully_reranked": sum(1 for i in single if i not in incomplete),
        "not_fully_reranked": incomplete,
        "call_p50": percentile(per_call, 0.50), "call_p95": percentile(per_call, 0.95),
        "turn_p50": percentile(per_turn, 0.50), "turn_p95": percentile(per_turn, 0.95), "turn_max": max(per_turn),
        "prompt_chars_mean": fmean(c["prompt_chars"] for c in asked) if asked else None,
        "prompt_tokens_mean": fmean(prompt_tokens) if prompt_tokens else None,
        "prompt_tokens_max": max(prompt_tokens, default=None),
        "output_tokens_mean": fmean(output_tokens) if output_tokens else None,
        "turn_failures": dict(Counter(c["failure"] for turn in turns.values() for c in turn if c["failure"])),
        "attempts": len(attempts),
        "attempt_failures": dict(Counter(a.failure for a in attempts if a.failure)),
        "served_fallbacks": [r.id for r in rows if r.rerank_failure],
    }


def _number(value: Optional[float], digits: int = 0) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def rerank_lines(block: Dict[str, Any]) -> List[str]:
    multi = block["turns"] - block["single_query_turns"]
    multi_full = block["fully_reranked"] - block["single_query_fully_reranked"]
    return [
        "## What the reranker costs", "",
        f"**Fully reranked within {block['budget_seconds']} s: {block['fully_reranked']} of {block['turns']} chat turns "
        f"({100 * block['fully_reranked_share']:.0f}%)**: {block['single_query_fully_reranked']} of "
        f"{block['single_query_turns']} with one query, {multi_full} of {multi} with several sub-queries (at most "
        f"{block['max_calls_per_turn']}), which share the time.", "",
        "| Seconds | p50 | p95 | max |\n|---|---|---|---|",
        f"| per call | {_number(block['call_p50'], 2)} | {_number(block['call_p95'], 2)} | |",
        f"| **per chat turn** | {_number(block['turn_p50'], 2)} | **{_number(block['turn_p95'], 2)}** | {_number(block['turn_max'], 2)} |",
        "",
        f"Requests sent in this run: {block['attempts']}, failed: {block['attempt_failures'] or 'none'}. Failures inside the "
        f"chat turns: {block['turn_failures'] or 'none'} (\"{NO_TIME_LEFT}\" = not sent, the turn's time was used up).", "",
        f"Prompt: {_number(block['prompt_chars_mean'])} characters, {_number(block['prompt_tokens_mean'])} tokens on average, "
        f"{_number(block['prompt_tokens_max'])} at most; output {_number(block['output_tokens_mean'])} tokens. Scored in fusion "
        f"order because the ranking failed: {', '.join(block['served_fallbacks']) or 'none'}.", "",
    ]
