"""The app's reranker for the evals: the same prompt, parsing and 4 s limit, plus an on-disk cache of its
replies, pacing under the free tier and a log of what each call cost.

The model can order the same passages differently on a second call, so a cached reply is also what makes a
re-run repeatable. A cached reply keeps the latency and token counts of the call that produced it. A failed
call is logged, never cached, and leaves the fusion order, as in the app.
"""
import json
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

from google import genai
from google.genai import errors as genai_errors

from app.core.tracing import UsageSink
from app.generation.passage_reranker import GeminiPassageReranker, parse_ranking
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


class CachedReranker:
    """A Reranker (app/retrieval/reranker.py) for eval runs."""

    def __init__(
        self,
        client: genai.Client,
        model_name: str,
        cache: ResultCache,
        limiter: Optional[RateLimiter] = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.inner = GeminiPassageReranker(client, model_name)
        self.cache = cache
        self.limiter = limiter
        self._clock = clock
        self._calls: List[RerankCall] = []

    def take_calls(self) -> List[RerankCall]:
        """The calls since the last take, in order: one chat turn's, when taken around one."""
        calls, self._calls = self._calls, []
        return calls

    def rank(self, query: str, passages: Sequence[str], usage: Optional[UsageSink] = None) -> List[int]:
        prompt = self.inner.prompt_text(query, passages)
        key = cache_key({"kind": CACHE_KIND, "model": self.inner.model_name, "prompt": prompt})
        stored = self.cache.get(key)
        if stored is not None:
            record = json.loads(stored)
            self._calls.append(RerankCall(**record["call"], cached=True))
            return parse_ranking(record["reply"], len(passages))

        if self.limiter is not None:
            self.limiter.acquire()
        sink = UsageSink()
        started = self._clock()
        try:
            reply = self.inner.generate(prompt, sink)
            ranking = parse_ranking(reply, len(passages))
        except RerankError as exc:
            cause = exc.__cause__
            if isinstance(cause, genai_errors.APIError) and is_daily_quota(cause):
                # Not a fallback: the rest of the run would quietly measure the fusion order instead.
                raise DailyQuotaExhausted(f"{self.inner.model_name} daily request quota exhausted") from exc
            self._calls.append(RerankCall(
                self._clock() - started, len(passages), len(prompt), failure=str(exc),
            ))
            raise
        call = {
            "seconds": self._clock() - started, "passages": len(passages), "prompt_chars": len(prompt),
            "prompt_tokens": sink.usage.prompt if sink.usage else None,
            "output_tokens": sink.usage.candidates + sink.usage.thoughts if sink.usage else None,
        }
        self.cache.put(key, CACHE_KIND, json.dumps({"reply": reply, "call": call}))
        self._calls.append(RerankCall(**call))
        return ranking
