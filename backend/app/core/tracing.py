"""Request tracing with Langfuse Cloud (O1, Day 23): the app's only door to the Langfuse SDK.

One `Tracer` is built per process in services/container.py and handed to the services that trace
(constructor injection, like every other long-lived object). Without Langfuse keys it is a
`NoopTracer`: tests, CI and the eval send nothing.

Rules this module enforces, so callers can't forget them:
- **Masking.** Every input, output and metadata value goes through `mask_payload` before the SDK
  sees it (JWTs, `*token=` parameters, emails and key-shaped strings redacted; long strings and lists
  cut). The SDK's own `mask=` hook runs the same function again as a backstop.
- **Content opt-in.** Callers wrap user content (question, passages, prompt, answer) in
  `tracer.content(...)`; with LANGFUSE_CAPTURE_CONTENT off it becomes its length.
- **Fail closed.** A tracing failure (the SDK, the masking, a bad value) goes through `guarded`, the one
  approved catch-all: logged as a WARNING once per kind of operation, then quietly, and
  the request carries on untraced. Tracing must never turn a working chat into a failed one.
- **Our spans only.** The client gets its own TracerProvider instead of becoming the process-wide
  OpenTelemetry provider, and exports only Langfuse spans: a library with OpenTelemetry
  instrumentation can't add its spans (and their data) to our traces.
- **No exception text.** A failed span records the exception's class, never its message (which can
  hold SQL, prompts or user text) and never a stack trace.
"""
import logging
import threading
import re
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, ContextManager, Dict, Iterator, List, Literal, Optional, Protocol, Sequence, Set, Tuple, TypeVar

from langfuse import Langfuse, is_langfuse_span, propagate_attributes
from langfuse.api import NotFoundError
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter

from app.core.config import Settings
from app.core.logging import redact_secrets
from app.core.request_id import NO_REQUEST_ID, current_request_id, set_trace_id

logger = logging.getLogger("rag_assistant.tracing")

ObservationType = Literal["span", "generation", "embedding", "retriever", "guardrail", "chain"]
Level = Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"]

# A whole prompt fits (6 passages × 800 characters + question + project instructions): cutting it at the
# end would drop the question, the part a trace is read for.
MAX_STRING_CHARS = 10000
MAX_LIST_ITEMS = 20
MAX_DICT_KEYS = 50
MAX_DEPTH = 8
# Langfuse drops a propagated trace attribute longer than this, with only a log line of its own.
MAX_TRACE_ATTRIBUTE_CHARS = 200

KEY_REDACTED = "[key redacted]"
TOO_DEEP = "[nested too deep]"
ARRAY_OMITTED = "[array omitted]"

# Gemini, Langfuse and Tavily key shapes: the keys this app holds.
_KEY = re.compile(
    r"\b(?:AIza[0-9A-Za-z_-]{20,}|sk-lf-[0-9A-Za-z-]{8,}|pk-lf-[0-9A-Za-z-]{8,}|tvly-[0-9A-Za-z_-]{8,})"
)


def mask_text(text: str) -> str:
    # redact_secrets covers JWTs, *token= parameters and emails (the log filter's rules, G8).
    masked = _KEY.sub(KEY_REDACTED, redact_secrets(text))
    if len(masked) > MAX_STRING_CHARS:
        return f"{masked[:MAX_STRING_CHARS]}… [+{len(masked) - MAX_STRING_CHARS} chars]"
    return masked


def mask_payload(value: Any, depth: int = 0) -> Any:
    """A JSON-safe copy of ``value`` with secrets and emails redacted and its size bounded."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return mask_text(value)
    if depth >= MAX_DEPTH:
        return TOO_DEEP
    if isinstance(value, dict):
        items = list(value.items())
        masked = {mask_text(str(k))[:100]: mask_payload(v, depth + 1) for k, v in items[:MAX_DICT_KEYS]}
        if len(items) > MAX_DICT_KEYS:
            masked["…"] = f"[+{len(items) - MAX_DICT_KEYS} more keys]"
        return masked
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        masked_items: List[Any] = [mask_payload(v, depth + 1) for v in items[:MAX_LIST_ITEMS]]
        if len(items) > MAX_LIST_ITEMS:
            masked_items.append(f"[+{len(items) - MAX_LIST_ITEMS} more]")
        return masked_items
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    # numpy without importing it: a scalar becomes its Python value; an array (an embedding) is
    # never sent — it is large and meaningless in a trace.
    if hasattr(value, "dtype") and hasattr(value, "item"):
        return mask_payload(value.item(), depth) if getattr(value, "ndim", 1) == 0 else ARRAY_OMITTED
    return mask_text(str(value))


def omit_content(value: Any) -> str:
    """What a content field becomes with LANGFUSE_CAPTURE_CONTENT off: its size only."""
    if isinstance(value, str):
        return f"[content off: {len(value)} chars]"
    if isinstance(value, (list, tuple, dict)):
        return f"[content off: {len(value)} items]"
    return "[content off]"


def _sdk_mask(*, data: Any, **_: Any) -> Any:
    return mask_payload(data)


# --- the tracing boundary --------------------------------------------------------------------------

T = TypeVar("T")

# Operation kinds already warned about in this process. A broken tracer fails on every span of every
# request; one line per kind says so without flooding the log (owner's checkpoint 2 note 3).
_warned_operations: Set[str] = set()
_warned_lock = threading.Lock()


def _warn(operation: str, exc: Exception) -> None:
    with _warned_lock:
        if operation in _warned_operations:
            return
        _warned_operations.add(operation)
    # The class only: the message could carry the payload that failed.
    logger.warning(
        "Tracing: %s failed (%s); continuing without it (further %s failures are not logged)",
        operation, type(exc).__name__, operation,
    )


def guarded(operation: str, call: Callable[[], T], fallback: T) -> T:
    """Run one tracing call; on any failure, warn (once per kind) and return ``fallback``.

    This is the single approved catch-all in the codebase (Day 23, owner's approval change 3): the
    exception to the "no bare Exception" rule. Tracing is optional and runs inside every request, the
    SDK and its OpenTelemetry layers can raise anything (a bad value, a full queue, a bug in a
    future version), and a request must never fail because its trace did. Every tracing call in this
    module goes through here, and nothing outside tracing may use it.
    """
    try:
        return call()
    except Exception as exc:  # the one approved catch-all: see the docstring
        _warn(operation, exc)
        return fallback


# --- token usage (Day 24) --------------------------------------------------------------------------

usage_logger = logging.getLogger("rag_assistant.usage")

USAGE_UNKNOWN = "unknown"
USAGE_REPORTED = "reported"


@dataclass(frozen=True)
class TokenUsage:
    """One Gemini call's token counts, from its response's ``usage_metadata``.

    Gemini's counts overlap: ``cached`` is part of ``prompt`` (the discounted share of it), and
    ``thoughts`` (thinking tokens, billed as output) is not part of ``candidates``.
    """

    prompt: int
    cached: int
    candidates: int
    thoughts: int

    def as_langfuse_usage(self) -> Dict[str, int]:
        """Langfuse's usage buckets are exclusive: ``input`` must not contain ``input_cached_tokens``, or
        the cached share is counted (and priced) twice. Langfuse derives ``total`` as the sum. The keys
        are the ones the custom model definition prices (docs/runbooks/deploy.md, Tracing)."""
        return {
            "input": max(self.prompt - self.cached, 0),
            "input_cached_tokens": self.cached,
            "output": self.candidates,
            "output_reasoning_tokens": self.thoughts,
        }

    def as_metadata(self) -> Dict[str, Any]:
        return {
            "usage": USAGE_REPORTED, "prompt_tokens": self.prompt, "cached_tokens": self.cached,
            "output_tokens": self.candidates, "thinking_tokens": self.thoughts,
        }


@dataclass
class UsageSink:
    """Where a Gemini call leaves its usage for the caller's span. ``usage`` stays None ("unknown") when
    the response carried none, or the call never finished: an error, a stream that stopped early, a
    client that disconnected. Unknown is never reported as zeros, which would read as a free call."""

    usage: Optional[TokenUsage] = None


def _count(metadata: Any, name: str) -> int:
    value = getattr(metadata, name, None)
    return 0 if value is None else int(value)


def _read_usage(response: Any) -> Optional[TokenUsage]:
    metadata = getattr(response, "usage_metadata", None)
    if metadata is None or getattr(metadata, "prompt_token_count", None) is None:
        return None
    return TokenUsage(
        prompt=_count(metadata, "prompt_token_count"),
        cached=_count(metadata, "cached_content_token_count"),
        candidates=_count(metadata, "candidates_token_count"),
        thoughts=_count(metadata, "thoughts_token_count"),
    )


def read_usage(response: Any) -> Optional[TokenUsage]:
    """The usage of a Gemini response (for a stream, its final chunk), or None.

    Through ``guarded``: usage is bookkeeping, so a response of an unexpected shape costs its usage,
    never the answer the user receives.
    """
    return guarded("reading token usage", lambda: _read_usage(response), None)


def _record_usage(call: str, model: str, response: Any, sink: Optional[UsageSink]) -> Optional[TokenUsage]:
    usage = read_usage(response)
    if sink is not None:
        sink.usage = usage
    if usage is None:
        usage_logger.info("Gemini usage %s (%s): unknown", call, model)
    else:
        usage_logger.info(
            "Gemini usage %s (%s): prompt %d (cached %d), output %d, thinking %d",
            call, model, usage.prompt, usage.cached, usage.candidates, usage.thoughts,
        )
    return usage


def record_usage(call: str, model: str, response: Any, sink: Optional[UsageSink]) -> Optional[TokenUsage]:
    """Read the response's usage, log it (counts only, never content) and leave it in ``sink``.

    Never raises (``guarded``, like every tracing call): it runs right after a successful Gemini call,
    and a bookkeeping failure must not cost the user the answer that call already produced.
    """
    return guarded("recording token usage", lambda: _record_usage(call, model, response, sink), None)


def usage_span_fields(sink: UsageSink) -> Dict[str, Any]:
    """The span update for a finished call: Langfuse usage when known, else only ``usage: unknown``."""
    if sink.usage is None:
        return {"metadata": {"usage": USAGE_UNKNOWN}}
    return {"usage_details": sink.usage.as_langfuse_usage(), "metadata": sink.usage.as_metadata()}


# --- spans -----------------------------------------------------------------------------------------

CLIENT_DISCONNECTED = "client disconnected"


def exit_status(exc: BaseException) -> Tuple[Level, str]:
    """How a span records an exception: its class at ERROR, with two exceptions.

    - GeneratorExit means the user closed the stream (navigated away, stopped the answer): the request
      didn't fail, so it is a normal level with "client disconnected", never ERROR.
    - An HTTP error (anything with an int ``status_code``, FastAPI's HTTPException included, read
      without importing the web layer into core) is "HTTP 409": WARNING for a 4xx refusal (the
      request was wrong, not the app), ERROR for a 5xx.
    """
    if isinstance(exc, GeneratorExit):
        return "DEFAULT", CLIENT_DISCONNECTED
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int):
        return ("WARNING" if status_code < 500 else "ERROR"), f"HTTP {status_code}"
    return "ERROR", type(exc).__name__


class Span(Protocol):
    def update(
        self,
        *,
        input: Any = None,
        output: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        level: Optional[Level] = None,
        status_message: Optional[str] = None,
        completion_start_time: Optional[datetime] = None,
        model: Optional[str] = None,
        usage_details: Optional[Dict[str, int]] = None,
    ) -> None: ...

    def child(
        self,
        name: str,
        *,
        as_type: ObservationType = "span",
        input: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        model: Optional[str] = None,
        prompt: Any = None,
    ) -> "Span":
        """``prompt``: a managed prompt's link (``ResolvedPrompt.link``, Day 25) on a generation; Langfuse
        then counts the generation under that prompt version. None (a repo copy) links nothing."""
        ...

    def record_exception(self, exc: BaseException) -> None: ...

    def end(self) -> None: ...

    @property
    def trace_id(self) -> Optional[str]:
        """The trace this span belongs to (32 hex characters), or None when tracing is off (Day 24)."""
        ...


ScoreDataType = Literal["NUMERIC", "BOOLEAN", "CATEGORICAL"]

# A prompt fetch runs in a background thread (core/prompts.py), never on a request; these only bound
# how long that thread waits on Langfuse.
PROMPT_FETCH_TIMEOUT_SECONDS = 5
PROMPT_FETCH_RETRIES = 1


@dataclass(frozen=True)
class PromptUnavailable:
    """No version to serve: ``missing`` = this project has no such prompt or nothing under the label (not
    synced yet); ``error`` = the fetch failed (network, auth, Langfuse down); ``off`` = no tracer."""

    reason: Literal["missing", "error", "off"]


PROMPT_MISSING = PromptUnavailable("missing")
PROMPT_FETCH_ERROR = PromptUnavailable("error")
PROMPT_TRACING_OFF = PromptUnavailable("off")

# The SDK logs each failed prompt fetch itself (a WARNING for 404, an ERROR with the exception text
# otherwise), on every retry. core/prompts.py reports each prompt's outage once instead, so these two
# records are dropped (PromptFetchLogFilter, installed on the "langfuse" logger by build_tracer).
_SDK_PROMPT_FETCH_MESSAGES = frozenset({
    "Prompt '%s' not found during refresh, evicting from cache.",
    "Error while fetching prompt '%s': %s",
})


class PromptFetchLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return record.msg not in _SDK_PROMPT_FETCH_MESSAGES


@dataclass(frozen=True)
class FetchedPrompt:
    """A prompt version as Langfuse served it (Day 25), unchecked: core/prompts.py validates it against
    the prompt's contract before anything uses it. ``link`` is the SDK object, for generation spans."""

    text: Any
    config: Any
    version: Optional[int]
    link: Any


# --- datasets and experiments (Day 26, E3) -----------------------------------------------------------
# Used by the golden eval only (eval/golden/experiment.py); nothing on the app's request path calls them.

# Every synced item carries its own id in its metadata, so an evaluator (which the SDK hands the item's
# metadata, not the item) can find the scores its task computed.
ITEM_ID_KEY = "item_id"


@dataclass(frozen=True)
class DatasetRecord:
    """One dataset item as synced: ``id`` is stable (the golden id), so a re-sync updates, never duplicates."""

    id: str
    input: Any
    expected_output: Any
    metadata: Dict[str, Any]


@dataclass(frozen=True)
class ItemScore:
    name: str
    value: float | str
    data_type: ScoreDataType
    comment: Optional[str] = None


@dataclass(frozen=True)
class ItemOutcome:
    """What one task run returns: the trace's output (content-switched by the tracer) and its scores."""

    output: Any
    scores: List[ItemScore]


@dataclass(frozen=True)
class ExperimentReport:
    """``unlinked``: item ids that ran but were not recorded in Langfuse (tracing off, the item not in the
    dataset, or the experiment call failed): their results are still the caller's, untraced."""

    experiment_id: Optional[str]
    url: Optional[str]
    unlinked: List[str]


ExperimentTask = Callable[[str], ItemOutcome]


class _SkippedAfterFailure(RuntimeError):
    """An item not run because an earlier item's task raised (the experiment stops, as a local loop would)."""


class Tracer(Protocol):
    capture_content: bool
    # True only for a working Langfuse tracer: a failed build falls back to the no-op, which reports off.
    # /health shows it (Day 24), so the staging smoke can tell traced from silently untraced.
    enabled: bool

    def content(self, value: Any) -> Any: ...

    def span(
        self,
        name: str,
        *,
        as_type: ObservationType = "span",
        input: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        model: Optional[str] = None,
        prompt: Any = None,
    ) -> ContextManager["Span"]: ...

    def open_trace(
        self, name: str, *, input: Any = None, metadata: Optional[Dict[str, Any]] = None
    ) -> ContextManager["Span"]: ...

    def trace_attributes(
        self,
        *,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
    ) -> ContextManager[None]: ...

    def score(
        self,
        *,
        trace_id: str,
        name: str,
        value: float | str,
        score_id: str,
        data_type: ScoreDataType,
        comment: Optional[str] = None,
    ) -> None:
        """Attach a score to a trace (Day 24). ``score_id`` is deterministic, so sending the same score
        again (a changed thumb) overwrites it instead of adding a second one. Queued for the background
        exporter: the caller never waits on Langfuse, and a failure is swallowed (``guarded``)."""
        ...

    def fetch_prompt(self, name: str, *, label: str) -> "FetchedPrompt | PromptUnavailable":
        """The version of prompt ``name`` that ``label`` points at, straight from Langfuse (a blocking
        HTTP call: only core/prompts.py's background threads call it), or why there is none. A missing
        prompt is an expected state before the first sync and logs nothing here; any other failure is
        logged once per process (``guarded``). core/prompts.py reports each prompt's outage once."""
        ...

    def sync_dataset(self, name: str, *, description: str, records: Sequence[DatasetRecord]) -> int:
        """Create dataset ``name`` if needed and upsert ``records`` by id (Day 26). Returns how many were
        synced: 0 with tracing off or after a failure (``guarded``, warned once)."""
        ...

    def run_experiment(
        self,
        *,
        dataset: str,
        run_name: str,
        description: str,
        metadata: Dict[str, str],
        item_ids: Sequence[str],
        task: ExperimentTask,
    ) -> ExperimentReport:
        """Run ``task`` once per item id, in order, one at a time (free-tier pacing), each as a Langfuse
        experiment item of ``dataset`` with the task's scores (Day 26). The task's spans (``span``, same
        client) nest under the item's ``experiment-item-run``, environment ``sdk-experiment``.

        Fails closed: tracing off, an item missing from the dataset, or a failing experiment call runs the
        remaining items locally, untraced (``unlinked``). The first exception a task raises stops the run
        and propagates, as it would from a plain loop."""
        ...

    def flush(self) -> None: ...

    def shutdown(self) -> None: ...


class NoopSpan:
    def update(
        self,
        *,
        input: Any = None,
        output: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        level: Optional[Level] = None,
        status_message: Optional[str] = None,
        completion_start_time: Optional[datetime] = None,
        model: Optional[str] = None,
        usage_details: Optional[Dict[str, int]] = None,
    ) -> None:
        return None

    def child(
        self,
        name: str,
        *,
        as_type: ObservationType = "span",
        input: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        model: Optional[str] = None,
        prompt: Any = None,
    ) -> "NoopSpan":
        return self

    def record_exception(self, exc: BaseException) -> None:
        return None

    def end(self) -> None:
        return None

    @property
    def trace_id(self) -> Optional[str]:
        return None


NOOP_SPAN = NoopSpan()


class NoopTracer:
    """Tracing off: every call does nothing and costs next to nothing."""

    capture_content = False
    enabled = False

    def content(self, value: Any) -> Any:
        return value

    @contextmanager
    def span(
        self,
        name: str,
        *,
        as_type: ObservationType = "span",
        input: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        model: Optional[str] = None,
        prompt: Any = None,
    ) -> Iterator[NoopSpan]:
        yield NOOP_SPAN

    @contextmanager
    def open_trace(
        self, name: str, *, input: Any = None, metadata: Optional[Dict[str, Any]] = None
    ) -> Iterator[NoopSpan]:
        yield NOOP_SPAN

    @contextmanager
    def trace_attributes(
        self,
        *,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
    ) -> Iterator[None]:
        yield None

    def score(
        self,
        *,
        trace_id: str,
        name: str,
        value: float | str,
        score_id: str,
        data_type: ScoreDataType,
        comment: Optional[str] = None,
    ) -> None:
        return None

    def fetch_prompt(self, name: str, *, label: str) -> "FetchedPrompt | PromptUnavailable":
        return PROMPT_TRACING_OFF

    def sync_dataset(self, name: str, *, description: str, records: Sequence[DatasetRecord]) -> int:
        return 0

    def run_experiment(
        self,
        *,
        dataset: str,
        run_name: str,
        description: str,
        metadata: Dict[str, str],
        item_ids: Sequence[str],
        task: ExperimentTask,
    ) -> ExperimentReport:
        for item_id in item_ids:
            task(item_id)
        return ExperimentReport(experiment_id=None, url=None, unlinked=list(item_ids))

    def flush(self) -> None:
        return None

    def shutdown(self) -> None:
        return None


# Stateless, so one shared instance is safe: the default for code built outside the container
# (the retrieval and generation evals), which must never trace.
NOOP_TRACER = NoopTracer()


@contextmanager
def child_span(
    parent: Span,
    name: str,
    *,
    as_type: ObservationType = "span",
    input: Any = None,
    metadata: Optional[Dict[str, Any]] = None,
    model: Optional[str] = None,
    prompt: Any = None,
) -> Iterator[Span]:
    """An explicit child of ``parent`` that is always ended, recording how the block exited.

    Unlike ``Tracer.span`` it doesn't use the current context, so it may contain ``yield``s: an SSE
    generator resumes in a different copy of the context on every frame (The concept, Day 23 brief).
    """
    span = parent.child(name, as_type=as_type, input=input, metadata=metadata, model=model, prompt=prompt)
    try:
        yield span
    except BaseException as exc:
        span.record_exception(exc)
        raise
    finally:
        span.end()


def _only_set(**fields: Any) -> Dict[str, Any]:
    return {k: v for k, v in fields.items() if v is not None}


class _LangfuseSpan:
    """One Langfuse observation; every call goes through ``guarded``."""

    def __init__(self, observation: Any) -> None:
        self._observation = observation
        # Set once code gives the span a level itself ("no passages found" → WARNING): that judgement
        # is more precise than the exception class record_exception would write over it on the way out.
        self._explicit_level = False

    def update(
        self,
        *,
        input: Any = None,
        output: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        level: Optional[Level] = None,
        status_message: Optional[str] = None,
        completion_start_time: Optional[datetime] = None,
        model: Optional[str] = None,
        usage_details: Optional[Dict[str, int]] = None,
    ) -> None:
        if level is not None:
            self._explicit_level = True
        guarded("span update", lambda: self._observation.update(**_only_set(
            input=mask_payload(input), output=mask_payload(output), metadata=mask_payload(metadata),
            level=level, status_message=status_message,
            completion_start_time=completion_start_time, model=model,
            # Counts only (TokenUsage builds it): ints, never content, so nothing to mask.
            usage_details=usage_details,
        )), None)

    def child(
        self,
        name: str,
        *,
        as_type: ObservationType = "span",
        input: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        model: Optional[str] = None,
        prompt: Any = None,
    ) -> Span:
        return guarded("span start", lambda: _LangfuseSpan(self._observation.start_observation(**_only_set(
            name=name, as_type=as_type, input=mask_payload(input), metadata=mask_payload(metadata), model=model,
            prompt=prompt,
        ))), NOOP_SPAN)

    def record_exception(self, exc: BaseException) -> None:
        """Record how the block exited, unless the code already set the level (a disconnect always wins)."""
        if self._explicit_level and not isinstance(exc, GeneratorExit):
            return
        level, message = exit_status(exc)
        self.update(level=level, status_message=message)

    def end(self) -> None:
        guarded("span end", self._observation.end, None)

    @property
    def trace_id(self) -> Optional[str]:
        def read() -> Optional[str]:
            value = getattr(self._observation, "trace_id", None)
            return str(value) if value else None

        return guarded("reading the trace id", read, None)


class LangfuseTracer:
    enabled = True

    def __init__(self, client: Langfuse, capture_content: bool) -> None:
        self._client = client
        self.capture_content = capture_content

    def content(self, value: Any) -> Any:
        return value if self.capture_content else omit_content(value)

    @contextmanager
    def _current(
        self,
        name: str,
        as_type: ObservationType,
        input: Any,
        metadata: Optional[Dict[str, Any]],
        model: Optional[str],
        end_on_exit: bool,
        prompt: Any = None,
    ) -> Iterator[Span]:
        """The span is the current one inside the block, so spans started there nest under it."""
        stack = ExitStack()

        def start() -> Span:
            return _LangfuseSpan(stack.enter_context(self._client.start_as_current_observation(**_only_set(
                name=name, as_type=as_type, input=mask_payload(input), metadata=mask_payload(metadata),
                model=model, end_on_exit=end_on_exit, prompt=prompt,
            ))))

        handle: Span = guarded("span start", start, NOOP_SPAN)
        # Log lines of this request carry the trace id from here on (Day 25). Only the first trace of a
        # request is kept, so a nested span (same trace) changes nothing.
        set_trace_id(handle.trace_id)
        try:
            yield handle
        except BaseException as exc:
            # A span left open (an SSE root) is recorded and ended by its owner instead: an update
            # after its end would be dropped with an OpenTelemetry warning.
            if end_on_exit:
                handle.record_exception(exc)
            raise
        finally:
            # Always closed as if the block succeeded: OpenTelemetry would otherwise record the
            # exception's message and stack trace on the span, unmasked. record_exception kept its class.
            guarded("span close", stack.close, None)

    def span(
        self,
        name: str,
        *,
        as_type: ObservationType = "span",
        input: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
        model: Optional[str] = None,
        prompt: Any = None,
    ) -> ContextManager[Span]:
        """A span that ends with the block; with no current span it starts a new trace."""
        return self._current(name, as_type, input, metadata, model, end_on_exit=True, prompt=prompt)

    def open_trace(
        self, name: str, *, input: Any = None, metadata: Optional[Dict[str, Any]] = None
    ) -> ContextManager[Span]:
        """A trace root that stays open after the block: an SSE stream ends it later, from other
        threadpool calls, with ``end()``. Current only inside the block (context doesn't survive the
        stream's thread hops), so the stream's own spans are explicit ``child()``ren. The caller owns
        the rest: ``record_exception`` and ``end`` on every path."""
        return self._current(name, "chain", input, metadata, None, end_on_exit=False)

    @contextmanager
    def trace_attributes(
        self,
        *,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
    ) -> Iterator[None]:
        """Trace-level attributes (Users / Sessions views, filters) on the current span and every span
        started inside the block. Values are strings of at most 200 characters (Langfuse's limit)."""
        stack = ExitStack()

        # The request id joins a trace to its log lines (Day 25); outside a request there is none.
        request_id = current_request_id()
        if request_id != NO_REQUEST_ID:
            metadata = {**(metadata or {}), "request_id": request_id}

        def enter() -> None:
            propagated = None
            if metadata:
                # Numbers and booleans keep their type (Langfuse decodes v5 metadata values); anything
                # else becomes masked text.
                propagated = {
                    k: v if isinstance(v, (bool, int, float)) else mask_text(str(v))[:MAX_TRACE_ATTRIBUTE_CHARS]
                    for k, v in metadata.items() if v is not None
                }
            stack.enter_context(propagate_attributes(**_only_set(
                user_id=user_id, session_id=session_id, metadata=propagated, tags=tags,
            )))

        guarded("trace attributes", enter, None)
        try:
            yield None
        finally:
            guarded("trace attributes close", stack.close, None)

    def score(
        self,
        *,
        trace_id: str,
        name: str,
        value: float | str,
        score_id: str,
        data_type: ScoreDataType,
        comment: Optional[str] = None,
    ) -> None:
        # create_score only queues the score for the background exporter (no network call here). The
        # comment is the user's own text: content-switched and masked like every other payload.
        guarded("score", lambda: self._client.create_score(**_only_set(
            trace_id=trace_id, name=name, value=value, score_id=score_id, data_type=data_type,
            comment=mask_text(str(self.content(comment))) if comment else None,
        )), None)

    def fetch_prompt(self, name: str, *, label: str) -> "FetchedPrompt | PromptUnavailable":
        def fetch() -> "FetchedPrompt | PromptUnavailable":
            # cache_ttl_seconds=0: core/prompts.py keeps its own cache with its own refresh rules, so the
            # SDK's cache (whose cold start blocks and whose fallback isn't remembered) stays out of it.
            try:
                prompt = self._client.get_prompt(
                    name, label=label, type="text", cache_ttl_seconds=0,
                    max_retries=PROMPT_FETCH_RETRIES, fetch_timeout_seconds=PROMPT_FETCH_TIMEOUT_SECONDS,
                )
            except NotFoundError:
                # Not synced to this project yet (or the label points nowhere): the repo copy is served.
                return PROMPT_MISSING
            return FetchedPrompt(
                text=getattr(prompt, "prompt", None), config=getattr(prompt, "config", None),
                version=getattr(prompt, "version", None), link=prompt,
            )

        return guarded("fetching a prompt", fetch, PROMPT_FETCH_ERROR)

    def sync_dataset(self, name: str, *, description: str, records: Sequence[DatasetRecord]) -> int:
        def sync() -> int:
            try:
                self._client.api.datasets.get(dataset_name=name)
            except NotFoundError:
                self._client.create_dataset(name=name, description=description)
            for record in records:
                # Upserts by id: a re-sync updates the item in place.
                self._client.create_dataset_item(
                    dataset_name=name, id=record.id, input=mask_payload(record.input),
                    expected_output=mask_payload(record.expected_output),
                    metadata=mask_payload({**record.metadata, ITEM_ID_KEY: record.id}),
                )
            return len(records)

        return guarded("syncing a dataset", sync, 0)

    def run_experiment(
        self,
        *,
        dataset: str,
        run_name: str,
        description: str,
        metadata: Dict[str, str],
        item_ids: Sequence[str],
        task: ExperimentTask,
    ) -> ExperimentReport:
        wanted = list(item_ids)
        by_id: Dict[str, Any] = guarded(
            "reading a dataset",
            lambda: {item.id: item for item in self._client.get_dataset(dataset).items},
            {},
        )
        linked = [by_id[i] for i in wanted if i in by_id]
        done: Set[str] = set()
        outcomes: Dict[str, ItemOutcome] = {}
        # The first task exception, re-raised once the SDK returns: it catches every item's exception
        # itself (logging it), so without this a daily-quota stop would quietly fail every later item.
        raised: List[BaseException] = []

        def sdk_task(*, item: Any, **_: Any) -> Any:
            if raised:
                raise _SkippedAfterFailure(f"not run: an earlier item failed ({type(raised[0]).__name__})")
            try:
                outcome = task(item.id)
            except BaseException as exc:
                raised.append(exc)
                raise
            done.add(item.id)
            outcomes[item.id] = outcome
            return self.content(outcome.output)

        def sdk_scores(*, metadata: Any = None, **_: Any) -> List[Dict[str, Any]]:
            outcome = outcomes.get((metadata or {}).get(ITEM_ID_KEY, ""))
            if outcome is None:
                return []
            return [
                _only_set(name=s.name, value=s.value, data_type=s.data_type, comment=s.comment)
                for s in outcome.scores
            ]

        result = None
        if linked:
            result = guarded("running an experiment", lambda: self._client.run_experiment(
                name=dataset, run_name=run_name, description=description, data=linked, task=sdk_task,
                evaluators=[sdk_scores], max_concurrency=1, metadata=dict(metadata),
            ), None)
        if raised:
            raise raised[0]
        # Fail closed: whatever Langfuse did not run (not in the dataset, or the call failed) runs here.
        unlinked = [i for i in wanted if i not in done]
        for item_id in unlinked:
            task(item_id)
        return ExperimentReport(
            experiment_id=getattr(result, "experiment_id", None), url=getattr(result, "experiment_url", None),
            unlinked=unlinked,
        )

    def flush(self) -> None:
        guarded("flush", self._client.flush, None)

    def shutdown(self) -> None:
        guarded("shutdown", self._client.shutdown, None)


def build_tracer(settings: Settings, span_exporter: Optional[SpanExporter] = None) -> Tracer:
    """The process's tracer: Langfuse when both keys are set, otherwise a no-op.

    Building the client opens no connection (spans are exported by a background thread in batches).
    ``span_exporter`` replaces the OTLP exporter; tests pass an in-memory one.
    """
    if not settings.tracing_enabled:
        logger.info("Tracing off (no Langfuse keys)")
        return NOOP_TRACER

    def build() -> Tracer:
        sdk_logger = logging.getLogger("langfuse")
        if not any(isinstance(f, PromptFetchLogFilter) for f in sdk_logger.filters):
            sdk_logger.addFilter(PromptFetchLogFilter())
        client = Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY.get_secret_value(),
            base_url=settings.LANGFUSE_HOST,
            environment=settings.LANGFUSE_ENVIRONMENT,
            release=settings.RENDER_GIT_COMMIT or "local",
            mask=_sdk_mask,
            should_export_span=is_langfuse_span,
            tracer_provider=TracerProvider(),
            span_exporter=span_exporter,
        )
        return LangfuseTracer(client, capture_content=settings.LANGFUSE_CAPTURE_CONTENT)

    # A tracing problem must not stop the app from starting.
    tracer: Tracer = guarded("building the Langfuse client", build, NOOP_TRACER)
    if tracer is not NOOP_TRACER:
        logger.info(
            "Tracing to Langfuse: environment %s, content %s",
            settings.LANGFUSE_ENVIRONMENT, "on" if settings.LANGFUSE_CAPTURE_CONTENT else "off",
        )
    return tracer
