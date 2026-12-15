"""Day 25: JSON log lines with request_id and trace_id, G8 redaction applied to them, and the trace id
surviving the thread hops of a streamed response."""
import json
import logging
from typing import Any, Dict, Iterator, List

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.core.logging import (
    EMAIL_REDACTED,
    JWT_REDACTED,
    TOKEN_REDACTED,
    JsonLogFormatter,
    RedactSecretsFilter,
    RequestIdFilter,
)
from app.core.request_id import (
    NO_REQUEST_ID,
    NO_TRACE_ID,
    RequestContext,
    RequestIdMiddleware,
    current_trace_id,
    request_context_var,
    set_trace_id,
)

LOGGER_NAME = "rag_assistant.test_json_logs"
TRACE_ID = "0123456789abcdef0123456789abcdef"
# Built at runtime: keeps secret-shaped literals out of the repo (GitGuardian, the /ship scan).
JWT = ".".join(("ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiI0MiJ9", "c2lnbmF0dXJlLXBhcnQ"))
EMAIL = "jane.doe" + "@" + "uni.example.edu"


class JsonCapture(logging.Handler):
    """Formats records the way the app's handlers do in json mode: G8 filter, ids, JSON formatter."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: List[str] = []
        self.addFilter(RequestIdFilter())
        self.addFilter(RedactSecretsFilter())
        self.setFormatter(JsonLogFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))

    def entries(self) -> List[Dict[str, Any]]:
        return [json.loads(line) for line in self.lines]


@pytest.fixture
def captured() -> Iterator[JsonCapture]:
    handler = JsonCapture()
    log = logging.getLogger(LOGGER_NAME)
    old_level = log.level
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    yield handler
    log.removeHandler(handler)
    log.setLevel(old_level)


def test_a_line_is_one_json_object_with_the_ids(captured: JsonCapture) -> None:
    token = request_context_var.set(RequestContext(request_id="req-1", trace_id=TRACE_ID))
    try:
        logging.getLogger(LOGGER_NAME).info("answered in %d ms", 812)
    finally:
        request_context_var.reset(token)

    assert len(captured.lines) == 1 and "\n" not in captured.lines[0]
    entry = captured.entries()[0]
    assert set(entry) == {"ts", "level", "logger", "message", "request_id", "trace_id"}
    assert entry["message"] == "answered in 812 ms"
    assert entry["level"] == "INFO" and entry["logger"] == LOGGER_NAME
    assert entry["request_id"] == "req-1" and entry["trace_id"] == TRACE_ID
    assert entry["ts"].endswith("+00:00")  # UTC, ISO-8601


def test_outside_a_request_both_ids_are_a_dash(captured: JsonCapture) -> None:
    logging.getLogger(LOGGER_NAME).info("startup")
    entry = captured.entries()[0]
    assert entry["request_id"] == NO_REQUEST_ID and entry["trace_id"] == NO_TRACE_ID


def test_g8_redaction_applies_to_the_json_line(captured: JsonCapture) -> None:
    log = logging.getLogger(LOGGER_NAME)
    log.info(f"callback http://x/auth/callback?token={JWT} for {EMAIL}")
    log.info("Authorization: Bearer %s, user %s", JWT, EMAIL)

    raw = "\n".join(captured.lines)
    assert JWT not in raw and "eyJ" not in raw
    assert EMAIL not in raw and "jane.doe" not in raw
    first, second = captured.entries()
    assert TOKEN_REDACTED in first["message"] and EMAIL_REDACTED in first["message"]
    assert JWT_REDACTED in second["message"] and EMAIL_REDACTED in second["message"]


def test_an_exception_gives_its_class_never_its_traceback(captured: JsonCapture) -> None:
    try:
        raise ValueError(f"SELECT * FROM users WHERE email = '{EMAIL}'")
    except ValueError:
        logging.getLogger(LOGGER_NAME).exception("query failed")

    entry = captured.entries()[0]
    assert entry["exc_type"] == "ValueError"
    assert "SELECT" not in captured.lines[0] and "Traceback" not in captured.lines[0]


def test_set_trace_id_keeps_the_first_trace_and_ignores_calls_outside_a_request() -> None:
    set_trace_id(TRACE_ID)  # no request: nothing to write into
    assert current_trace_id() == NO_TRACE_ID

    token = request_context_var.set(RequestContext(request_id="req-2"))
    try:
        set_trace_id(TRACE_ID)
        set_trace_id("f" * 32)
        set_trace_id(None)
        assert current_trace_id() == TRACE_ID
    finally:
        request_context_var.reset(token)


def build_streaming_app() -> FastAPI:
    app = FastAPI()
    log = logging.getLogger(LOGGER_NAME)

    @app.get("/stream")
    def stream_route() -> StreamingResponse:
        def events() -> Iterator[str]:
            # Each step runs in its own thread-pool call with a copy of the context, as the chat's
            # SSE generator does: the trace id set in the first step must still be there in the last.
            set_trace_id(TRACE_ID)
            log.info("first step")
            yield "data: one\n\n"
            log.info("second step")
            yield "data: two\n\n"
            log.info("last step")

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.get("/plain")
    def plain_route() -> Dict[str, str]:
        log.info("no trace here")
        return {"ok": "yes"}

    app.add_middleware(RequestIdMiddleware)
    return app


def test_the_trace_id_reaches_every_step_of_a_stream_and_not_the_next_request(captured: JsonCapture) -> None:
    client = TestClient(build_streaming_app())

    streamed = client.get("/stream")
    plain = client.get("/plain")

    entries = captured.entries()
    stream_lines = [e for e in entries if e["message"].endswith("step")]
    assert [e["message"] for e in stream_lines] == ["first step", "second step", "last step"]
    assert {e["trace_id"] for e in stream_lines} == {TRACE_ID}
    assert {e["request_id"] for e in stream_lines} == {streamed.headers["x-request-id"]}

    plain_line = next(e for e in entries if e["message"] == "no trace here")
    assert plain_line["trace_id"] == NO_TRACE_ID
    assert plain_line["request_id"] == plain.headers["x-request-id"]
