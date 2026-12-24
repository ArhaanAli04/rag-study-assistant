import logging
from typing import List, Dict, Any
import requests
from tavily import TavilyClient  # [web:56][web:59]
from tavily.errors import (
    BadRequestError,
    ForbiddenError,
    InvalidAPIKeyError,
    MissingAPIKeyError,
    TimeoutError as TavilyTimeoutError,
    UsageLimitExceededError,
)
from urllib.parse import urlparse

from app.core.config import settings

logger = logging.getLogger("rag_assistant.retrieval.web")


class WebSearchError(RuntimeError):
    """A Tavily reply this client can't use: an unexpected status or response shape (Day 26)."""


# What a web search can fail with: no key configured (RuntimeError below), a reply we can't use
# (WebSearchError), Tavily's own errors (its TimeoutError wraps requests' timeouts), or the HTTP layer
# underneath (requests.RequestException: connection errors, other HTTP statuses, a body that isn't JSON).
# search() turns everything else it can meet into WebSearchError, so callers that treat web results as
# optional catch exactly these and a Tavily failure never fails a chat turn.
WEB_SEARCH_ERRORS: tuple[type[Exception], ...] = (
    RuntimeError,
    WebSearchError,
    BadRequestError,
    ForbiddenError,
    InvalidAPIKeyError,
    MissingAPIKeyError,
    TavilyTimeoutError,
    UsageLimitExceededError,
    requests.RequestException,
)

ALLOWED_DOMAINS = [
    "wikipedia.org",
    ".edu",
    "arxiv.org",
    "stackexchange.com",
    "stackoverflow.com",
    "geeksforgeeks.org",
]


def _is_credible(url: str) -> bool:
    try:
        netloc = urlparse(url).netloc.lower()
    except Exception:
        return False
    for dom in ALLOWED_DOMAINS:
        if dom.startswith("."):
            if netloc.endswith(dom):
                return True
        elif dom in netloc:
            return True
    return False


class WebSearchClient:
    """
    Light wrapper around Tavily Search API for academic/technical sources.
    """

    def __init__(self, api_key: str | None = None):
        api_key = api_key or settings.TAVILY_API_KEY.get_secret_value()
        if not api_key:
            raise RuntimeError("TAVILY_API_KEY not set")
        self.client = TavilyClient(api_key=api_key)

    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """
        Returns a list of results: {url, title, content}
        """
        try:
            resp = self.client.search(
                query,
                max_results=max_results,
                search_depth="advanced",
                topic="general",
                include_answer=False,
            )  # [web:56][web:59][web:65]
        except (TypeError, AttributeError) as exc:
            # Both come from inside tavily-python on a reply it doesn't expect. It ends a non-200 reply with
            # `raise response.raise_for_status()`, which for a status raise_for_status accepts (1xx / 3xx) is
            # `raise None`, a TypeError; and its search() calls `.get` on the decoded body, an AttributeError when
            # the body is JSON but not an object (a list, null, a string).
            raise WebSearchError(f"Tavily returned a reply it can't parse ({type(exc).__name__})") from exc
        raw_results = resp.get("results", []) if isinstance(resp, dict) else None
        if not isinstance(raw_results, list):
            raise WebSearchError("Tavily returned an unexpected response shape")
        filtered: List[Dict[str, Any]] = []
        for r in raw_results:
            if not isinstance(r, dict):
                continue
            url = r.get("url")
            if not isinstance(url, str) or not _is_credible(url):
                continue
            content = r.get("content") or r.get("raw_content") or ""
            title = r.get("title")
            filtered.append(
                {
                    "url": url,
                    "title": title if isinstance(title, str) else "",
                    "content": content if isinstance(content, str) else "",
                }
            )
        # Day 26: an empty web result has two causes (Tavily found nothing / the allowlist dropped it all);
        # this line tells them apart. Counts only: no query, no URL.
        logger.info("Web search: %d results, %d on the domain allowlist", len(raw_results), len(filtered))
        return filtered
