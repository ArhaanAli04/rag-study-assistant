"""The app's reranker for the evals: the same prompt, parsing and deadline, plus an on-disk cache of its
replies, pacing under the free tier and a log of what each call cost.

The model can order the same passages differently on a second call, so a stored reply is what makes a re-run
repeatable. It keeps the latency of the call that produced it: a reply slower than the deadline is a timeout
again on replay. A failure is never stored on disk.

``fresh`` ignores the stored replies (and replaces them), so every question is timed anew. Within one run each
prompt is asked once, whatever the outcome: a second try would hide the first one's failure.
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
    DEADLINE_SECONDS,
    TIMEOUT,
    GeminiPassageReranker,
    parse_ranking,
)
from app.retrieval.reranker import RerankError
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


def _as_the_app_waits(call: RerankCall) -> RerankCall:
    """The app gives up at the deadline, whatever the call would have brought later (Day 29). The stored record keeps
    the real latency, so another deadline can be judged without new requests."""
    return call if call.seconds <= DEADLINE_SECONDS else replace(call, seconds=DEADLINE_SECONDS, failure=TIMEOUT)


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
        self._clock = clock
        self._calls: List[RerankCall] = []
        self._outcomes: Dict[str, Tuple[str, RerankCall]] = {}  # this run's: prompt key → reply, call

    def take_calls(self) -> List[RerankCall]:
        """The calls since the last take: one chat turn's, when taken around one."""
        calls, self._calls = self._calls, []
        return calls

    def rank(self, query: str, passages: Sequence[str], usage: Optional[UsageSink] = None) -> List[int]:
        prompt = self.inner.prompt_text(query, passages)
        key = cache_key({"kind": CACHE_KIND, "model": self.inner.model_name, "prompt": prompt})
        outcome = self._outcomes.get(key) or self._stored(key)
        reply, call = outcome if outcome is not None else self._ask(key, prompt, len(passages))
        self._calls.append(call)
        if call.failure is not None:
            raise RerankError(call.failure)
        return parse_ranking(reply, len(passages))

    def _stored(self, key: str) -> Optional[Tuple[str, RerankCall]]:
        stored = None if self.fresh else self.cache.get(key)
        if stored is None:
            return None
        record = json.loads(stored)
        call = RerankCall(**record["call"], cached=True)
        return record["reply"], _as_the_app_waits(call)

    def _ask(self, key: str, prompt: str, passages: int) -> Tuple[str, RerankCall]:
        if self.limiter is not None:
            self.limiter.acquire()
        sink = UsageSink()
        reply = ""
        failure: Optional[str] = None
        started = self._clock()
        try:
            reply = self.inner.generate(prompt, sink)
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
        call = _as_the_app_waits(call)
        self._outcomes[key] = (reply, call)
        return reply, call


# ---------- what it cost ----------

class RerankedTurn(Protocol):
    """One question's result. ``rerank_calls`` holds its chat turn's one call, or nothing when none was made."""
    id: str
    sub_queries: int
    rerank_calls: List[Dict[str, Any]]


def percentile(values: Sequence[float], q: float) -> Optional[float]:
    """Nearest rank: always a value that was measured."""
    ordered = sorted(values)
    return ordered[max(0, ceil(q * len(ordered)) - 1)] if ordered else None


def rerank_summary(rows: Sequence[RerankedTurn]) -> Optional[Dict[str, Any]]:
    turns = [(row, call) for row in rows for call in row.rerank_calls]
    if not turns:
        return None
    calls = [call for _, call in turns]
    seconds = [c["seconds"] for c in calls]
    split = [call for row, call in turns if row.sub_queries > 1]
    prompt_tokens = [c["prompt_tokens"] for c in calls if c["prompt_tokens"] is not None]
    output_tokens = [c["output_tokens"] for c in calls if c["output_tokens"] is not None]
    reranked = sum(1 for c in calls if not c["failure"])
    return {
        "deadline_seconds": DEADLINE_SECONDS,
        "questions": len(rows), "turns": len(turns), "requests_sent": sum(1 for c in calls if not c["cached"]),
        "reranked": reranked, "reranked_share": reranked / len(turns),
        "split_turns": len(split), "split_reranked": sum(1 for c in split if not c["failure"]),
        "p50": percentile(seconds, 0.50), "p95": percentile(seconds, 0.95), "max": max(seconds),
        "failures": dict(Counter(c["failure"] for c in calls if c["failure"])),
        "fusion_order": [row.id for row, call in turns if call["failure"]],
        "prompt_chars_mean": fmean(c["prompt_chars"] for c in calls),
        "prompt_tokens_mean": fmean(prompt_tokens) if prompt_tokens else None,
        "prompt_tokens_max": max(prompt_tokens, default=None),
        "output_tokens_mean": fmean(output_tokens) if output_tokens else None,
    }


def _number(value: Optional[float], digits: int = 0) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def rerank_lines(block: Dict[str, Any]) -> List[str]:
    return [
        "## What the reranker costs", "",
        f"One call per chat turn, deadline {block['deadline_seconds']} s. **Reranked in time: {block['reranked']} of "
        f"{block['turns']} turns ({100 * block['reranked_share']:.0f}%)**, among them {block['split_reranked']} of "
        f"{block['split_turns']} split into sub-queries. Requests sent in this run: {block['requests_sent']} (the rest "
        "replayed stored replies with their first latency).", "",
        "| Seconds per turn | p50 | p95 | max |\n|---|---|---|---|",
        f"| rerank | {_number(block['p50'], 2)} | **{_number(block['p95'], 2)}** | {_number(block['max'], 2)} |", "",
        f"Failures: {block['failures'] or 'none'}. Served in fusion order because of one: "
        f"{', '.join(block['fusion_order']) or 'none'}.", "",
        f"Prompt: {_number(block['prompt_chars_mean'])} characters, {_number(block['prompt_tokens_mean'])} tokens on average, "
        f"{_number(block['prompt_tokens_max'])} at most; output {_number(block['output_tokens_mean'])} tokens.", "",
    ]
