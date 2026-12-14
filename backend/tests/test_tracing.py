"""Day 23 (O1): the tracer core — masking, the content switch, the no-op default, failing closed.

Spans are checked on a real Langfuse client whose OTLP exporter is replaced by an in-memory one, so
nothing leaves the machine (the suite's socket guard would refuse it anyway).
"""
import json
import logging
import uuid
from typing import Any, Dict, Iterator, List, Tuple

import numpy as np
import pytest
from opentelemetry import trace as otel_trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from app.core import tracing
from app.core.config import settings
from app.core.logging import EMAIL_REDACTED
from app.core.tracing import (
    KEY_REDACTED,
    MAX_LIST_ITEMS,
    MAX_STRING_CHARS,
    NOOP_SPAN,
    NOOP_TRACER,
    LangfuseTracer,
    build_tracer,
    child_span,
    mask_payload,
    mask_text,
    omit_content,
)



def fake_secret(kind: str) -> str:
    """Fake secret-shaped values, built at runtime: keeps secret-shaped literals out of the repo for
    the /ship safety scan and GitGuardian."""
    fragments = {
        "jwt": ("ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiI0MiJ9", "c2lnbmF0dXJlLXBhcnQ"),
        "gemini": ("AI" + "za", "SyA0123456789abcdefghijklmn"),
        "langfuse_secret": ("sk" + "-lf-", "1234abcd-ef"),
        "langfuse_public": ("pk" + "-lf-", "5678abcd"),
        "tavily": ("tv" + "ly-", "abcdef123456"),
    }
    return ".".join(fragments["jwt"]) if kind == "jwt" else "".join(fragments[kind])


JWT = fake_secret("jwt")
GEMINI_KEY = fake_secret("gemini")


@pytest.fixture(autouse=True)
def propagate_app_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    """caplog listens on the root logger; setup_logging() (run once any test imports app.main) stops
    "rag_assistant" records from propagating there."""
    monkeypatch.setattr(logging.getLogger("rag_assistant"), "propagate", True)


@pytest.fixture(autouse=True)
def fresh_warning_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Warnings are once per operation kind per process; each test starts with none given."""
    monkeypatch.setattr(tracing, "_warned_operations", set())


@pytest.fixture
def make_tracer() -> Iterator[Any]:
    """A Langfuse-backed tracer exporting into memory. Each gets its own public key: the SDK keeps one
    client per key for the whole process."""
    built: List[LangfuseTracer] = []

    def make(capture_content: bool = True) -> Tuple[LangfuseTracer, InMemorySpanExporter]:
        exporter = InMemorySpanExporter()
        key = uuid.uuid4().hex
        test_settings = settings.model_copy(update={
            "LANGFUSE_PUBLIC_KEY": f"pk-lf-test-{key}",
            "LANGFUSE_SECRET_KEY": SecretStr(f"sk-lf-test-{key}"),
            "LANGFUSE_CAPTURE_CONTENT": capture_content,
            "RENDER_GIT_COMMIT": "abc1234",
        })
        tracer = build_tracer(test_settings, span_exporter=exporter)
        assert isinstance(tracer, LangfuseTracer)
        built.append(tracer)
        return tracer, exporter

    yield make
    for tracer in built:
        tracer.shutdown()


def finished(tracer: LangfuseTracer, exporter: InMemorySpanExporter) -> Dict[str, ReadableSpan]:
    tracer.flush()
    return {span.name: span for span in exporter.get_finished_spans()}


def all_attribute_text(spans: Dict[str, ReadableSpan]) -> str:
    return json.dumps([dict(s.attributes or {}) for s in spans.values()], default=str)


# --- masking ---------------------------------------------------------------------------------------

def test_mask_text_redacts_jwts_token_parameters_emails_and_keys() -> None:
    text = (
        f"bearer {JWT} url /chat/stream?token=abc.def&x=1 mail Jane.Doe+notes@uni.example.ac.in "
        f"gemini {GEMINI_KEY} langfuse {fake_secret('langfuse_secret')} {fake_secret('langfuse_public')} "
        f"tavily {fake_secret('tavily')}"
    )
    masked = mask_text(text)

    assert JWT not in masked and "abc.def" not in masked
    assert "Jane.Doe" not in masked and EMAIL_REDACTED in masked
    for secret in (GEMINI_KEY, fake_secret("langfuse_secret"), fake_secret("langfuse_public"), fake_secret("tavily")):
        assert secret not in masked
    assert masked.count(KEY_REDACTED) == 4


def test_mask_text_bounds_long_strings() -> None:
    masked = mask_text("x" * (MAX_STRING_CHARS + 500))
    assert masked.startswith("x" * MAX_STRING_CHARS)
    assert masked.endswith("[+500 chars]")


def test_mask_payload_walks_containers_and_bounds_them() -> None:
    payload = {
        "user": {"email": "a@b.co", "id": 42},
        "chunks": [f"chunk {i}" for i in range(MAX_LIST_ITEMS + 5)],
        "score": np.float32(0.5),
        "embedding": np.zeros(3072, dtype=np.float32),
        "flags": (True, None),
    }
    masked = mask_payload(payload)

    assert masked["user"] == {"email": EMAIL_REDACTED, "id": 42}
    assert len(masked["chunks"]) == MAX_LIST_ITEMS + 1 and masked["chunks"][-1] == "[+5 more]"
    assert masked["score"] == pytest.approx(0.5)
    assert masked["embedding"] == tracing.ARRAY_OMITTED
    assert masked["flags"] == [True, None]
    json.dumps(masked)  # JSON-safe


def test_mask_payload_stops_at_depth() -> None:
    nested: Dict[str, Any] = {}
    cursor = nested
    for _ in range(20):
        cursor["next"] = {}
        cursor = cursor["next"]
    assert tracing.TOO_DEEP in json.dumps(mask_payload(nested))


def test_omit_content_keeps_only_the_size() -> None:
    assert omit_content("a question") == "[content off: 10 chars]"
    assert omit_content(["a", "b"]) == "[content off: 2 items]"
    assert omit_content(None) == "[content off]"


# --- building --------------------------------------------------------------------------------------

def test_no_keys_means_the_noop_tracer() -> None:
    assert settings.LANGFUSE_PUBLIC_KEY == ""  # conftest keeps a developer's .env keys out
    assert build_tracer(settings) is NOOP_TRACER


def test_noop_tracer_accepts_every_call() -> None:
    with NOOP_TRACER.open_trace("chat", input="q") as root:
        with NOOP_TRACER.trace_attributes(user_id="1", session_id="2", metadata={"a": 1}):
            with NOOP_TRACER.span("x", as_type="retriever") as span:
                span.update(output="y")
        child = root.child("generation", as_type="generation")
        child.end()
        root.end()
    assert root is NOOP_SPAN
    NOOP_TRACER.flush()
    NOOP_TRACER.shutdown()


def test_a_client_that_cannot_be_built_falls_back_to_noop(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(**_: Any) -> None:
        raise RuntimeError("cannot build")

    monkeypatch.setattr(tracing, "Langfuse", broken)
    test_settings = settings.model_copy(update={
        "LANGFUSE_PUBLIC_KEY": "pk-lf-x", "LANGFUSE_SECRET_KEY": SecretStr("sk-lf-x"),
    })
    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        assert build_tracer(test_settings) is NOOP_TRACER
    assert "building the Langfuse client failed (RuntimeError)" in caplog.text
    assert "cannot build" not in caplog.text  # the class only, never the message


# --- spans on a real client ------------------------------------------------------------------------

def test_span_tree_parents_attributes_and_masking(make_tracer: Any) -> None:
    tracer, exporter = make_tracer()
    with tracer.open_trace("chat", input=tracer.content(f"why? {JWT} me@uni.edu")) as root:
        with tracer.trace_attributes(user_id="42", tags=["quick"]):
            with tracer.span("guardrail", as_type="guardrail") as guard:
                guard.update(output={"refused": False})
            with tracer.trace_attributes(session_id="7", metadata={"doc_version": 3, "scope": "p:5"}):
                with tracer.span("retrieve", as_type="retriever"):
                    with tracer.span("vector_search"):
                        pass
    generation = root.child("generation", as_type="generation", model="gemini-test", input={"key": GEMINI_KEY})
    generation.update(output=tracer.content("the answer"))
    generation.end()
    root.end()
    spans = finished(tracer, exporter)

    assert set(spans) == {"chat", "guardrail", "retrieve", "vector_search", "generation"}
    root_id = spans["chat"].context.span_id
    assert spans["chat"].parent is None
    for name in ("guardrail", "retrieve", "generation"):
        assert spans[name].parent.span_id == root_id
    assert spans["vector_search"].parent.span_id == spans["retrieve"].context.span_id
    assert len({s.context.trace_id for s in spans.values()}) == 1

    root_attrs = spans["chat"].attributes
    assert root_attrs["user.id"] == "42" and root_attrs["session.id"] == "7"
    assert root_attrs["langfuse.environment"] == "development"
    assert root_attrs["langfuse.release"] == "abc1234"
    assert spans["generation"].attributes["langfuse.observation.model.name"] == "gemini-test"

    text = all_attribute_text(spans)
    assert JWT not in text and "me@uni.edu" not in text and GEMINI_KEY not in text
    assert "the answer" in text  # content on


def test_content_off_sends_lengths_only(make_tracer: Any) -> None:
    tracer, exporter = make_tracer(capture_content=False)
    with tracer.span("chat", input=tracer.content("what is photosynthesis?")) as span:
        span.update(output=tracer.content("Plants make sugar."), metadata={"confidence": 81.5})
    spans = finished(tracer, exporter)

    text = all_attribute_text(spans)
    assert "photosynthesis" not in text and "Plants make sugar" not in text
    assert "[content off: 23 chars]" in text and "[content off: 18 chars]" in text
    assert "81.5" in text  # metadata is not content


def test_a_failed_block_records_the_class_only_and_reraises(make_tracer: Any) -> None:
    tracer, exporter = make_tracer()
    with pytest.raises(ValueError):
        with tracer.span("retrieve"):
            raise ValueError("SELECT * FROM secrets WHERE email='me@uni.edu'")
    span = finished(tracer, exporter)["retrieve"]

    assert span.attributes["langfuse.observation.level"] == "ERROR"
    assert span.attributes["langfuse.observation.status_message"] == "ValueError"
    assert "SELECT" not in all_attribute_text({"retrieve": span})
    assert not span.events  # no exception event, no stack trace


def test_a_closed_stream_is_client_disconnected_not_an_error(make_tracer: Any) -> None:
    tracer, exporter = make_tracer()
    with tracer.open_trace("chat") as root:
        pass
    generation = root.child("generation", as_type="generation")

    def stream() -> Iterator[str]:
        try:
            yield "token"
            yield "never sent"
        except GeneratorExit as exc:
            generation.record_exception(exc)
            root.record_exception(exc)
            raise
        finally:
            generation.end()
            root.end()

    frames = stream()
    assert next(frames) == "token"
    frames.close()  # what Starlette does when the user closes the stream
    spans = finished(tracer, exporter)

    for name in ("chat", "generation"):
        attributes = spans[name].attributes
        assert attributes["langfuse.observation.status_message"] == tracing.CLIENT_DISCONNECTED
        assert attributes["langfuse.observation.level"] == "DEFAULT"


def test_exit_status_maps_classes() -> None:
    assert tracing.exit_status(GeneratorExit()) == ("DEFAULT", "client disconnected")
    assert tracing.exit_status(RuntimeError("Gemini said: secret prompt")) == ("ERROR", "RuntimeError")

    class HttpError(Exception):
        def __init__(self, status_code: int) -> None:
            super().__init__("detail that may echo the request")
            self.status_code = status_code

    assert tracing.exit_status(HttpError(409)) == ("WARNING", "HTTP 409")  # the request was wrong
    assert tracing.exit_status(HttpError(503)) == ("ERROR", "HTTP 503")  # the app failed


def test_only_langfuse_spans_are_exported(make_tracer: Any) -> None:
    tracer, exporter = make_tracer()
    # A library instrumented with OpenTelemetry uses the global provider, which Langfuse never takes.
    with otel_trace.get_tracer("some.library").start_as_current_span("library-span"):
        with tracer.span("ours"):
            pass
    assert set(finished(tracer, exporter)) == {"ours"}


# --- failing closed --------------------------------------------------------------------------------

class _BrokenObservation:
    def update(self, **_: Any) -> None:
        raise RuntimeError("update")

    def start_observation(self, **_: Any) -> None:
        raise RuntimeError("child")

    def end(self) -> None:
        raise RuntimeError("end")


class _BrokenClient:
    def start_as_current_observation(self, **_: Any) -> None:
        raise RuntimeError("start")

    def flush(self) -> None:
        raise RuntimeError("flush")

    def shutdown(self) -> None:
        raise RuntimeError("shutdown")


def test_every_tracer_call_fails_closed(caplog: pytest.LogCaptureFixture) -> None:
    tracer = LangfuseTracer(_BrokenClient(), capture_content=True)  # type: ignore[arg-type]
    ran = []
    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        with tracer.open_trace("chat") as root:
            with tracer.span("retrieve") as span:
                ran.append("body")
                span.update(output="x")
        root.end()
        tracer.flush()
        tracer.shutdown()

        broken = tracing._LangfuseSpan(_BrokenObservation())
        broken.update(output="x")
        assert broken.child("generation") is NOOP_SPAN
        broken.end()

    assert ran == ["body"] and root is NOOP_SPAN
    # One line per kind: span start (open_trace, span, child), flush, shutdown, span update, span end.
    kinds = ("span start", "flush", "shutdown", "span update", "span end")
    for kind in kinds:
        assert caplog.text.count(f"Tracing: {kind} failed (RuntimeError)") == 1
    assert caplog.text.count("Tracing:") == len(kinds)


def test_warnings_are_once_per_kind_per_process(caplog: pytest.LogCaptureFixture) -> None:
    tracer = LangfuseTracer(_BrokenClient(), capture_content=True)  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        for _ in range(50):  # 50 requests with a broken tracer
            with tracer.span("retrieve"):
                pass
            tracer.flush()
    assert caplog.text.count("Tracing: span start failed") == 1
    assert caplog.text.count("Tracing: flush failed") == 1
    assert "further span start failures are not logged" in caplog.text


def test_guarded_returns_the_fallback_and_the_result() -> None:
    assert tracing.guarded("probe", lambda: 41 + 1, 0) == 42

    def boom() -> int:
        raise KeyError("x")

    assert tracing.guarded("probe", boom, -1) == -1


def test_masking_that_raises_never_reaches_the_caller(
    make_tracer: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tracer, _ = make_tracer()

    def broken_mask(value: Any, depth: int = 0) -> Any:
        raise TypeError("mask")

    monkeypatch.setattr(tracing, "mask_payload", broken_mask)
    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        with tracer.span("retrieve", input="q") as span:
            span.update(output="a")
    assert span is NOOP_SPAN
    assert "span start failed (TypeError)" in caplog.text


def test_trace_attributes_that_fail_still_run_the_block(
    make_tracer: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tracer, _ = make_tracer()

    def broken(**_: Any) -> None:
        raise RuntimeError("propagate")

    monkeypatch.setattr(tracing, "propagate_attributes", broken)
    ran = []
    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        with tracer.trace_attributes(user_id="1"):
            ran.append("body")
    assert ran == ["body"]
    assert "trace attributes failed (RuntimeError)" in caplog.text


def test_a_trace_records_the_request_id_and_the_request_logs_the_trace_id(make_tracer: Any) -> None:
    # Day 25: the join both ways. The trace's metadata has the request id; the request's log lines
    # (RequestIdFilter reads current_trace_id) have the trace id.
    from app.core.request_id import NO_TRACE_ID, RequestContext, current_trace_id, request_context_var

    tracer, exporter = make_tracer()
    token = request_context_var.set(RequestContext(request_id="req-day25"))
    try:
        with tracer.open_trace("chat") as root:
            with tracer.trace_attributes(user_id="42"):
                with tracer.span("guardrail"):
                    pass
        root.end()
        logged_trace_id = current_trace_id()
    finally:
        request_context_var.reset(token)
    spans = finished(tracer, exporter)

    assert logged_trace_id == root.trace_id and logged_trace_id != NO_TRACE_ID
    # Langfuse v5 stores metadata values JSON-encoded.
    request_ids = [json.loads(v) for k, v in spans["guardrail"].attributes.items() if k.endswith("metadata.request_id")]
    assert request_ids == ["req-day25"]
    assert current_trace_id() == NO_TRACE_ID  # outside the request again


# --- prompt management (Day 25) --------------------------------------------------------------------
def _text_prompt(name: str, version: int, text: str) -> Any:
    from langfuse.api import Prompt_Text
    from langfuse.model import TextPromptClient

    return TextPromptClient(Prompt_Text(
        name=name, version=version, prompt=text, config={"k": "v"}, labels=["production"], tags=[],
    ))


def test_fetch_prompt_reads_text_config_and_version_without_the_sdk_cache(
    make_tracer: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    tracer, _ = make_tracer()
    seen: Dict[str, Any] = {}

    def get_prompt(name: str, **kwargs: Any) -> Any:
        seen.update(kwargs, name=name)
        return _text_prompt(name, 4, "Hello {{query}}")

    monkeypatch.setattr(tracer._client, "get_prompt", get_prompt)
    fetched = tracer.fetch_prompt("topic-classifier", label="experiment")

    assert fetched is not None
    assert (fetched.text, fetched.config, fetched.version) == ("Hello {{query}}", {"k": "v"}, 4)
    assert seen["name"] == "topic-classifier" and seen["label"] == "experiment" and seen["type"] == "text"
    assert seen["cache_ttl_seconds"] == 0  # core/prompts.py caches; the SDK's cold start would block


def test_a_failed_prompt_fetch_returns_none(make_tracer: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    tracer, _ = make_tracer()

    def get_prompt(name: str, **kwargs: Any) -> Any:
        raise ConnectionError("langfuse unreachable")

    monkeypatch.setattr(tracer._client, "get_prompt", get_prompt)
    assert tracer.fetch_prompt("quiz", label="production") == tracing.PROMPT_FETCH_ERROR


def test_a_generation_links_its_prompt_version(make_tracer: Any) -> None:
    tracer, exporter = make_tracer()
    link = _text_prompt("chat-answer", 3, "system text")
    with tracer.open_trace("chat") as root:
        pass
    with child_span(root, "generation", as_type="generation", model="gemini-test", prompt=link):
        pass
    with tracer.span("extract_concepts", as_type="generation", prompt=None):  # a repo copy: no link
        pass
    root.end()
    spans = finished(tracer, exporter)

    linked = spans["generation"].attributes
    assert linked["langfuse.observation.prompt.name"] == "chat-answer"
    assert linked["langfuse.observation.prompt.version"] == 3
    assert "langfuse.observation.prompt.name" not in spans["extract_concepts"].attributes


def test_a_prompt_missing_in_the_project_is_missing_and_logs_nothing_here(
    make_tracer: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    # Before the first sync every prompt 404s; core/prompts.py reports that once per prompt, so neither
    # the tracer's guarded() nor (below) the SDK's own logger may add a line per retry.
    from langfuse.api import NotFoundError

    tracer, _ = make_tracer()

    def get_prompt(name: str, **kwargs: Any) -> Any:
        raise NotFoundError(body={"message": "Prompt not found"})

    monkeypatch.setattr(tracer._client, "get_prompt", get_prompt)
    for _ in range(3):
        assert tracer.fetch_prompt("quiz", label="production") == tracing.PROMPT_MISSING
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_the_sdks_per_fetch_prompt_logs_are_dropped(
    make_tracer: Any, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_tracer()  # installs the filter on the "langfuse" logger
    sdk_logger = logging.getLogger("langfuse")
    monkeypatch.setattr(sdk_logger, "level", logging.INFO)  # scripts' tests quiet it; the filter is what's tested
    sdk_logger.warning("Prompt '%s' not found during refresh, evicting from cache.", "quiz-label:production")
    sdk_logger.error("Error while fetching prompt '%s': %s", "quiz-label:production", "timeout")
    sdk_logger.warning("Some other SDK warning")

    messages = [r.getMessage() for r in caplog.records if r.name == "langfuse"]
    assert messages == ["Some other SDK warning"]
