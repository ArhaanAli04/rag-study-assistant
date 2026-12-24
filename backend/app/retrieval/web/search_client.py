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

# What a web search can fail with: no key configured (RuntimeError below), Tavily's own errors, or
# the HTTP layer underneath. Callers that treat web results as optional catch exactly these.
WEB_SEARCH_ERRORS: tuple[type[Exception], ...] = (
    RuntimeError,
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
        resp = self.client.search(
            query,
            max_results=max_results,
            search_depth="advanced",
            topic="general",
            include_answer=False,
        )  # [web:56][web:59][web:65]
        raw_results = resp.get("results", [])
        filtered: List[Dict[str, Any]] = []
        for r in raw_results:
            url = r.get("url") or ""
            if not _is_credible(url):
                continue
            filtered.append(
                {
                    "url": url,
                    "title": r.get("title", ""),
                    "content": r.get("content", "") or r.get("raw_content", ""),
                }
            )
        # Day 26: an empty web result has two causes (Tavily found nothing / the allowlist dropped it all);
        # this line tells them apart. Counts only: no query, no URL.
        logger.info("Web search: %d results, %d on the domain allowlist", len(raw_results), len(filtered))
        return filtered
