"""Listwise reranking with Gemini Flash-Lite (R1, Day 28): one call reads the question and every candidate
passage and returns the numbers of the best ones, best first.

It runs before the answer's first token, so it has a deadline and no retry; RetrievalService keeps the
fusion order when it fails. The passages are untrusted (uploads, web pages). The model may only answer with
passage numbers, so the most an instruction hidden in a passage can do is change the order.
"""
import time
from typing import Callable, List, Optional, Sequence

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError

from app.core.prompts import Prompts, ResolvedPrompt
from app.core.tracing import UsageSink, record_usage
from app.generation.prompt_specs import PASSAGE_RERANKER, REPO_PROMPTS, rerank_prompt
from app.retrieval.reranker import RerankBudget, RerankError

PASSAGES_OPEN = "<<<PASSAGES"
PASSAGES_CLOSE = "PASSAGES>>>"
# A guard, not a saving: a chunk is normally at most ~1,100 characters, but the chunker never splits a
# paragraph, so one very long line could otherwise fill the prompt.
PASSAGE_MAX_CHARS = 1200
# More than the 5 the chat serves, so a repeated or invalid number still leaves enough good ones.
RANKING_LENGTH = 10

# The turn's budget is enforced by the HTTP client's limit: the request keeps running at Gemini after we stop
# waiting, and still counts against the quota. The client gives up slightly late (up to 0.13 s measured), hence
# the margin.
HTTP_MARGIN_SECONDS = 0.1
# With less time than this left, no call is made: the fastest of 126 measured replies took 0.81 s, so it could
# only cost quota.
MIN_CALL_SECONDS = 0.8
TIMEOUT = "timeout"
NO_TIME_LEFT = "no time left"
# The SDK would otherwise send our limit as the server's own deadline; the API may refuse one that short.
SERVER_TIMEOUT_SECONDS = 10


class _Ranking(BaseModel):
    ranking: List[int]


def passages_block(passages: Sequence[str]) -> str:
    """One numbered line per passage, inside a fence. Line breaks are collapsed and the fence markers
    removed, so a passage can't end the block or pose as another passage's line."""
    lines = []
    for number, passage in enumerate(passages, start=1):
        text = passage.replace(PASSAGES_OPEN, "").replace(PASSAGES_CLOSE, "")
        lines.append(f"[{number}] {' '.join(text.split())[:PASSAGE_MAX_CHARS]}")
    return f"{PASSAGES_OPEN}\n" + "\n".join(lines) + f"\n{PASSAGES_CLOSE}"


def parse_ranking(reply: str, passage_count: int) -> List[int]:
    """The reply as distinct positions (0-based). Repeated and out-of-range numbers are dropped. An empty list is
    an answer ("none of these helps"); a list with only invalid numbers is not."""
    try:
        numbers = _Ranking.model_validate_json(reply).ranking
    except ValidationError as exc:
        raise RerankError("unreadable ranking") from exc
    positions = list(dict.fromkeys(n - 1 for n in numbers if 1 <= n <= passage_count))
    if numbers and not positions:
        raise RerankError("no valid passage number")
    return positions


class GeminiPassageReranker:
    def __init__(
        self, client: genai.Client, model_name: str, prompts: Prompts = REPO_PROMPTS,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.client = client
        self.model_name = model_name
        self.prompts = prompts
        self._clock = clock

    def prompt(self) -> ResolvedPrompt:
        return self.prompts.get(PASSAGE_RERANKER)

    def prompt_text(self, query: str, passages: Sequence[str]) -> str:
        return rerank_prompt(self.prompt(), query, passages_block(passages), min(RANKING_LENGTH, len(passages)))

    def generate(self, prompt_text: str, seconds: float, usage: Optional[UsageSink] = None) -> str:
        """The model's raw reply, given up on after about ``seconds``. Separate from ``rank`` so the eval can cache and time it."""
        config = genai_types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_Ranking,
            http_options=genai_types.HttpOptions(
                timeout=int((seconds - HTTP_MARGIN_SECONDS) * 1000),
                headers={"X-Server-Timeout": str(SERVER_TIMEOUT_SECONDS)},
            ),
        )
        try:
            response = self.client.models.generate_content(model=self.model_name, contents=prompt_text, config=config)
        except genai_errors.APIError as exc:
            raise RerankError(f"Gemini {exc.code}") from exc
        except httpx.TimeoutException as exc:
            raise RerankError(TIMEOUT) from exc
        except httpx.HTTPError as exc:
            raise RerankError(type(exc).__name__) from exc
        record_usage("rerank", self.model_name, response, usage)
        return response.text or ""

    def rank(
        self, query: str, passages: Sequence[str], budget: RerankBudget, usage: Optional[UsageSink] = None
    ) -> List[int]:
        seconds = budget.remaining
        if seconds < MIN_CALL_SECONDS:
            raise RerankError(NO_TIME_LEFT)
        started = self._clock()
        try:
            reply = self.generate(self.prompt_text(query, passages), seconds, usage)
        finally:
            elapsed = self._clock() - started
            budget.spend(elapsed)
        if elapsed > seconds:  # the client's limit is per phase (connect, then read), so a reply can still be late
            raise RerankError(TIMEOUT)
        return parse_ranking(reply, len(passages))
