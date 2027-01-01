"""Listwise reranking with Gemini Flash-Lite (R1, Day 28): one call reads the question and every candidate
passage and returns the numbers of the best ones, best first.

It runs before the answer's first token, so it has a deadline and no retry; the turn keeps the
fusion order when it fails (retrieval/context_assembly.py). The passages are untrusted (uploads, web pages). The model may only answer with
passage numbers, so the most an instruction hidden in a passage can do is change the order.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from contextvars import copy_context
from typing import List, Optional, Sequence

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError

from app.core.prompts import Prompts, ResolvedPrompt
from app.core.tracing import UsageSink, record_usage
from app.generation.prompt_specs import PASSAGE_RERANKER, REPO_PROMPTS, rerank_prompt
from app.retrieval.reranker import RerankError

PASSAGES_OPEN = "<<<PASSAGES"
PASSAGES_CLOSE = "PASSAGES>>>"
# A guard, not a saving: a chunk is normally at most ~1,100 characters, but the chunker never splits a
# paragraph, so one very long line could otherwise fill the prompt.
PASSAGE_MAX_CHARS = 1200
# More than the 5 the chat serves, so a repeated or invalid number still leaves enough good ones.
RANKING_LENGTH = 10

# How long a chat turn may wait for its ranking, in total (owner, Day 28). A request given up on still counts against
# the quota.
DEADLINE_SECONDS = 2.5
TIMEOUT = "timeout"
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
    def __init__(self, client: genai.Client, model_name: str, prompts: Prompts = REPO_PROMPTS) -> None:
        self.client = client
        self.model_name = model_name
        self.prompts = prompts

    def prompt(self) -> ResolvedPrompt:
        return self.prompts.get(PASSAGE_RERANKER)

    def prompt_text(self, query: str, passages: Sequence[str]) -> str:
        return rerank_prompt(self.prompt(), query, passages_block(passages), min(RANKING_LENGTH, len(passages)))

    def generate(self, prompt_text: str, usage: Optional[UsageSink] = None) -> str:
        """The model's raw reply. Separate from ``rank`` so the eval can cache and time it.

        The HTTP limit only makes an abandoned call end: it applies to each phase (connect, then every read), so a
        whole call can take longer (8 of Day 28's turns did). ``rank`` enforces the total."""
        config = genai_types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_Ranking,
            http_options=genai_types.HttpOptions(
                timeout=int(DEADLINE_SECONDS * 1000),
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

    def rank(self, query: str, passages: Sequence[str], usage: Optional[UsageSink] = None) -> List[int]:
        started = time.perf_counter()
        prompt_text = self.prompt_text(query, passages)
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rerank")
        try:
            # In a copy of the context, so the call's log lines keep the request id.
            call = executor.submit(copy_context().run, self.generate, prompt_text, usage)
            reply = call.result(timeout=max(DEADLINE_SECONDS - (time.perf_counter() - started), 0.0))
        except FutureTimeoutError as exc:
            raise RerankError(TIMEOUT) from exc
        finally:
            executor.shutdown(wait=False)  # never waits for a call that was given up on
        return parse_ranking(reply, len(passages))
