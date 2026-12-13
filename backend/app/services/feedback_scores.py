"""Langfuse scores mirrored from the app's own feedback records (Day 24).

Postgres stays the record (`messages.feedback`, `failed_queries`); these copies let Langfuse filter and
chart traces by what users thought of them. Two scores, each with a deterministic id so that sending it
again overwrites instead of duplicating:

- `user_feedback` — BOOLEAN, 1 = thumbs up, 0 = thumbs down; id `feedback-<message id>`: one per message,
  so a changed vote replaces the old one.
- `failed_query` — CATEGORICAL, the row's reason (`low_confidence`, `negative_feedback`); id
  `failed-query-<row id>`: one per failed_queries row, mirroring the table (a repeated thumbs-down that
  adds a second row adds a second score, as the table does, B11).

A message without a trace id (older than Day 24, or written while tracing was off) gets no score, and
nothing is logged: that is the normal state of every old message, not a problem. Sending never blocks
and never raises (Tracer.score queues through `guarded`).
"""
from typing import Optional

from app.core.tracing import Tracer

USER_FEEDBACK = "user_feedback"
FAILED_QUERY = "failed_query"

# failed_queries.reason values, also the failed_query score's value: one place for both.
LOW_CONFIDENCE_REASON = "low_confidence"  # the chat's automatic log (confidence below 30)
NEGATIVE_FEEDBACK_REASON = "negative_feedback"  # a thumbs-down


def feedback_score_id(message_id: int) -> str:
    return f"feedback-{message_id}"


def failed_query_score_id(failed_query_id: int) -> str:
    return f"failed-query-{failed_query_id}"


def score_feedback(
    tracer: Tracer, trace_id: Optional[str], message_id: int, feedback: str, comment: Optional[str]
) -> None:
    if not trace_id:
        return
    tracer.score(
        trace_id=trace_id, name=USER_FEEDBACK, value=1.0 if feedback == "up" else 0.0,
        score_id=feedback_score_id(message_id), data_type="BOOLEAN", comment=comment or None,
    )


def score_failed_query(tracer: Tracer, trace_id: Optional[str], failed_query_id: Optional[int], reason: str) -> None:
    if not trace_id or failed_query_id is None:
        return
    tracer.score(
        trace_id=trace_id, name=FAILED_QUERY, value=reason,
        score_id=failed_query_score_id(failed_query_id), data_type="CATEGORICAL",
    )
