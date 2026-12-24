"""Day 26: a Tavily failure never fails a chat turn.

hybrid_retrieve catches exactly WEB_SEARCH_ERRORS (+ EmbeddingError), not every exception, so WebSearchClient
must turn everything a search can meet into one of them. These run the real tavily-python client (the suite
otherwise swaps in FakeTavilyClient) over a faked `requests.post`, so Tavily's own status and timeout handling
is what is tested: raw network and timeout errors from requests, odd statuses, bodies and shapes.
"""
import importlib
import json
import logging
from typing import Any, Callable, Iterator, List

import pytest
import requests
from fastapi.testclient import TestClient

from app.main import create_app
from app.retrieval.web import search_client
from app.retrieval.web.search_client import WEB_SEARCH_ERRORS, WebSearchClient, WebSearchError
from tests.conftest import register_and_login
from tests.test_api_smoke import assert_contract, chat, upload

REAL_TAVILY_CLIENT = importlib.import_module("tavily.tavily").TavilyClient


def _response(status: int, body: bytes) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = body
    response.url = "https://api.tavily.com/search"
    return response


def _raises(exc: Exception) -> Callable[..., Any]:
    def post(*args: Any, **kwargs: Any) -> Any:
        raise exc
    return post


def _returns(status: int, body: bytes) -> Callable[..., Any]:
    return lambda *args, **kwargs: _response(status, body)


@pytest.fixture
def real_tavily(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(search_client, "TavilyClient", REAL_TAVILY_CLIENT)
    yield


FAILURES = [
    ("connection refused", _raises(requests.exceptions.ConnectionError("connection refused")), requests.RequestException),
    ("read timeout", _raises(requests.exceptions.ReadTimeout("read timed out")), Exception),  # Tavily's TimeoutError
    ("connect timeout", _raises(requests.exceptions.ConnectTimeout("connect timed out")), Exception),
    ("SSL error", _raises(requests.exceptions.SSLError("bad handshake")), requests.RequestException),
    ("HTTP 500", _returns(500, b"{}"), requests.HTTPError),
    ("HTTP 502 HTML", _returns(502, b"<html>Bad gateway</html>"), requests.HTTPError),
    ("HTTP 429 quota", _returns(429, b'{"detail": {"error": "limit"}}'), Exception),
    ("HTTP 302 (tavily raises None)", _returns(302, b""), WebSearchError),
    ("200 not JSON", _returns(200, b"<html>maintenance</html>"), requests.RequestException),
    ("200 a list", _returns(200, b"[]"), WebSearchError),
    ("200 null", _returns(200, b"null"), WebSearchError),
    ("200 a string", _returns(200, b'"busy"'), WebSearchError),
    ("200 results not a list", _returns(200, b'{"results": "none"}'), WebSearchError),
]


@pytest.mark.parametrize(("case", "post", "kind"), FAILURES, ids=[c[0] for c in FAILURES])
def test_every_search_failure_is_a_web_search_error(
    real_tavily: None, monkeypatch: pytest.MonkeyPatch, case: str, post: Callable[..., Any], kind: type,
) -> None:
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(WEB_SEARCH_ERRORS) as raised:
        WebSearchClient(api_key="test-key").search("who won the 2022 world cup")
    assert isinstance(raised.value, kind)


def test_odd_items_are_skipped_not_raised(real_tavily: None, monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps({"results": [
        "not a dict", {"url": None}, {"url": 42}, {"url": "https://spam.example/x", "content": "x"},
        {"url": "https://en.wikipedia.org/wiki/A", "title": 7, "content": {"nested": True}},
        {"url": "https://en.wikipedia.org/wiki/B", "title": "B", "content": "text"},
    ]}).encode()
    monkeypatch.setattr(requests, "post", _returns(200, body))

    results = WebSearchClient(api_key="test-key").search("q")

    assert results == [
        {"url": "https://en.wikipedia.org/wiki/A", "title": "", "content": ""},
        {"url": "https://en.wikipedia.org/wiki/B", "title": "B", "content": "text"},
    ]


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: List[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@pytest.mark.parametrize(
    ("post", "error"),
    [(_raises(requests.exceptions.ConnectionError("connection reset")), "ConnectionError"),
     (_raises(requests.exceptions.ReadTimeout("read timed out")), "TimeoutError")],
    ids=["network", "timeout"],
)
def test_the_chat_still_answers_from_documents_when_tavily_fails(
    web_search: Any, real_tavily: None, monkeypatch: pytest.MonkeyPatch, post: Callable[..., Any], error: str,
) -> None:
    monkeypatch.setattr(requests, "post", post)
    records, retrieval_logger = _Records(), logging.getLogger("rag_assistant.retrieval")
    retrieval_logger.addHandler(records)  # the app logger may not propagate to pytest's capture
    try:
        with TestClient(create_app()) as client:  # web search on (the default) with a Tavily key
            account = register_and_login(client)
            assert upload(client, account).status_code == 200
            result = assert_contract(chat(client, account))  # metadata → tokens → message_id → [DONE]
    finally:
        retrieval_logger.removeHandler(records)

    sources = result["metadata"]["sources"]
    assert sources and all(s.get("source_type") != "web" for s in sources)  # answered from the document
    assert f"Web search failed ({error}); continuing without web results" in records.messages
