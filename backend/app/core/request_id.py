"""Correlation IDs per HTTP request: the request ID, set by RequestIdMiddleware and returned to the
client as X-Request-ID, and (Day 25) the Langfuse trace ID once the request opens a trace. Both are
stamped on log lines by app.core.logging.RequestIdFilter; the trace records the request ID in its
metadata, so a log line leads to its trace and a trace to its log lines.
"""
import re
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional

from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = b"x-request-id"
NO_REQUEST_ID = "-"
NO_TRACE_ID = "-"
# A client-supplied ID is written into every log line of its request: anything outside this
# alphabet could forge lines (CR/LF) or bloat them, so it is replaced, not escaped.
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


@dataclass
class RequestContext:
    """Mutable on purpose. Starlette runs each step of a streaming response in a thread-pool call with
    a *copy* of the context, so a ContextVar set inside one step is gone in the next. The middleware
    sets the variable once, to this object; every copy then points at the same object, and a trace ID
    written into it by one step is seen by all later steps of the same request (the SSE chat stream)."""

    request_id: str
    trace_id: Optional[str] = None


# asyncio gives each task its own copy of the context, so concurrent requests never see each
# other's context; Starlette carries it into the thread pool that runs sync endpoints.
request_context_var: ContextVar[Optional[RequestContext]] = ContextVar("request_context", default=None)


def current_request_id() -> str:
    context = request_context_var.get()
    return context.request_id if context is not None else NO_REQUEST_ID


def current_trace_id() -> str:
    context = request_context_var.get()
    return context.trace_id if context is not None and context.trace_id else NO_TRACE_ID


def set_trace_id(trace_id: Optional[str]) -> None:
    """Record the request's trace. The first trace wins: a request opens at most one root, and a later
    call (a nested span's id is the same trace) must not overwrite it. Outside a request: nothing."""
    context = request_context_var.get()
    if context is not None and trace_id and context.trace_id is None:
        context.trace_id = trace_id


def incoming_request_id(headers: list[tuple[bytes, bytes]]) -> str | None:
    """The client's X-Request-ID if it is safe to log verbatim, else None."""
    for name, value in headers:
        if name.lower() == REQUEST_ID_HEADER:
            candidate = value.decode("latin-1")
            return candidate if _VALID_REQUEST_ID.fullmatch(candidate) else None
    return None


class RequestIdMiddleware:
    """Pure ASGI rather than BaseHTTPMiddleware, which re-wraps response bodies: /chat/stream is
    SSE, and the ID must stay set for the whole time the stream's generator runs.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = incoming_request_id(scope.get("headers", [])) or uuid.uuid4().hex
        token = request_context_var.set(RequestContext(request_id=request_id))

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != REQUEST_ID_HEADER]
                headers.append((REQUEST_ID_HEADER, request_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_context_var.reset(token)
