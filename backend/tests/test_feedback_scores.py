"""Day 24: messages.trace_id, and thumbs / failed queries mirrored as Langfuse scores.

The real chat and feedback routes, a real LangfuseTracer with an in-memory exporter, and the SDK's
create_score replaced by a recorder (it would only queue the score for the background exporter).
"""
import logging
from typing import Any, Dict, List, Tuple

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core import tracing
from app.core.tracing import LangfuseTracer
from app.db.models import FailedQuery, Message
from app.db.session import SessionLocal
from app.services.feedback_scores import FAILED_QUERY, USER_FEEDBACK
from tests.conftest import Account
from tests.test_api_smoke import assert_contract, chat, upload
from tests.test_chat_tracing import install, propagate_app_logs, root_of, traced, traces  # noqa: F401 (fixtures)

ScoreCall = Dict[str, Any]


@pytest.fixture
def scores(traced: Tuple[LangfuseTracer, InMemorySpanExporter], monkeypatch: pytest.MonkeyPatch) -> List[ScoreCall]:
    recorded: List[ScoreCall] = []
    tracer, _ = traced
    monkeypatch.setattr(tracer._client, "create_score", lambda **kwargs: recorded.append(kwargs))
    return recorded


def trace_id_of(message_id: int) -> Any:
    with SessionLocal() as db:
        return db.get(Message, message_id).trace_id


def vote(client: Any, account: Account, message_id: int, feedback: str, comment: str = "") -> Any:
    return client.post(
        f"/messages/{message_id}/feedback", headers=account.headers, json={"feedback": feedback, "comment": comment},
    )


def hex_trace_id(span: Any) -> str:
    return format(span.context.trace_id, "032x")


# --- trace_id on the assistant message -------------------------------------------------------------

def test_the_answer_stores_its_turns_trace_id(
    client: Any, account: Account, traced: Tuple[LangfuseTracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = traced
    assert upload(client, account).status_code == 200
    tracer.flush()
    exporter.clear()

    result = assert_contract(chat(client, account))
    (spans,) = traces(tracer, exporter)

    assert trace_id_of(result["message_id"]) == hex_trace_id(root_of(spans))


def test_a_cache_replay_stores_its_own_trace_id(
    client: Any, account: Account, traced: Tuple[LangfuseTracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = traced
    assert upload(client, account).status_code == 200
    first = assert_contract(chat(client, account))
    tracer.flush()
    exporter.clear()

    replay = assert_contract(chat(client, account))  # same question, new chat: from the semantic cache
    (spans,) = traces(tracer, exporter)

    assert trace_id_of(replay["message_id"]) == hex_trace_id(root_of(spans))
    assert trace_id_of(replay["message_id"]) != trace_id_of(first["message_id"])


def test_with_tracing_off_the_trace_id_is_null(client: Any, account: Account) -> None:
    assert upload(client, account).status_code == 200  # conftest: no Langfuse keys, the no-op tracer

    result = assert_contract(chat(client, account))

    assert trace_id_of(result["message_id"]) is None


# --- thumbs → user_feedback ------------------------------------------------------------------------

def test_a_changed_vote_overwrites_its_score_instead_of_adding_one(
    client: Any, account: Account, scores: List[ScoreCall]
) -> None:
    assert upload(client, account).status_code == 200
    message_id = assert_contract(chat(client, account))["message_id"]
    trace_id = trace_id_of(message_id)
    scores.clear()  # only the votes below

    assert vote(client, account, message_id, "up").json() == {"status": "ok", "message_id": message_id}
    assert vote(client, account, message_id, "down", "Missed page 2").status_code == 200

    feedback = [s for s in scores if s["name"] == USER_FEEDBACK]
    assert [(s["score_id"], s["value"], s["data_type"]) for s in feedback] == [
        (f"feedback-{message_id}", 1.0, "BOOLEAN"),
        (f"feedback-{message_id}", 0.0, "BOOLEAN"),  # same id: Langfuse keeps one score, value 0
    ]
    assert all(s["trace_id"] == trace_id for s in scores)
    assert feedback[1]["comment"] == "Missed page 2"  # content capture is on in this fixture


def test_a_thumbs_down_also_mirrors_its_failed_query(
    client: Any, account: Account, scores: List[ScoreCall]
) -> None:
    assert upload(client, account).status_code == 200
    message_id = assert_contract(chat(client, account))["message_id"]
    scores.clear()

    vote(client, account, message_id, "down")

    (mirrored,) = [s for s in scores if s["name"] == FAILED_QUERY]
    with SessionLocal() as db:
        row = db.query(FailedQuery).filter(FailedQuery.reason == "negative_feedback").order_by(FailedQuery.id.desc()).first()
    assert mirrored["value"] == "negative_feedback" and mirrored["data_type"] == "CATEGORICAL"
    assert mirrored["score_id"] == f"failed-query-{row.id}"
    assert mirrored["trace_id"] == trace_id_of(message_id)


def test_a_message_without_trace_id_is_skipped_silently(
    client: Any, account: Account, traced: Tuple[LangfuseTracer, InMemorySpanExporter],
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """Every message from before Day 24, or written with tracing off, has no trace id."""
    tracer, _ = traced
    assert upload(client, account).status_code == 200
    # The answer is written with tracing off: no trace id stored.
    install(client, monkeypatch, tracing.NOOP_TRACER)
    message_id = assert_contract(chat(client, account))["message_id"]
    assert trace_id_of(message_id) is None
    # Feedback arrives with tracing on.
    install(client, monkeypatch, tracer)
    recorded: List[ScoreCall] = []
    monkeypatch.setattr(tracer._client, "create_score", lambda **kwargs: recorded.append(kwargs))

    # Only the vote's records: the chat turn above logs its failed web search (no Tavily key in tests, Day 26).
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        response = vote(client, account, message_id, "down")

    assert response.status_code == 200 and response.json() == {"status": "ok", "message_id": message_id}
    with SessionLocal() as db:
        assert db.get(Message, message_id).feedback == "down"  # stored as before
        assert db.query(FailedQuery).filter(
            FailedQuery.session_id == db.get(Message, message_id).session_id,
            FailedQuery.reason == "negative_feedback",
        ).count() == 1
    assert recorded == []  # no score
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]  # and nothing logged


def test_a_failing_score_never_fails_the_vote(
    client: Any, account: Account, traced: Tuple[LangfuseTracer, InMemorySpanExporter],
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    tracer, _ = traced
    assert upload(client, account).status_code == 200
    message_id = assert_contract(chat(client, account))["message_id"]

    def broken_create_score(**_: Any) -> None:
        raise RuntimeError("langfuse down: secret detail")

    monkeypatch.setattr(tracer._client, "create_score", broken_create_score)
    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        response = vote(client, account, message_id, "up")

    assert response.status_code == 200
    with SessionLocal() as db:
        assert db.get(Message, message_id).feedback == "up"
    assert "score failed (RuntimeError)" in caplog.text and "secret detail" not in caplog.text


# --- low confidence → failed_query on the turn's trace ----------------------------------------------

def test_a_low_confidence_turn_mirrors_its_failed_query_on_its_trace(
    client: Any, account: Account, scores: List[ScoreCall]
) -> None:
    # No documents and no Tavily key: nothing is retrieved, so confidence is below 30.
    result = assert_contract(chat(client, account, "What is the capital of a country that does not exist?"))
    assert result["metadata"]["confidence"] < 30

    (mirrored,) = [s for s in scores if s["name"] == FAILED_QUERY]
    with SessionLocal() as db:
        row = db.query(FailedQuery).filter(
            FailedQuery.session_id == result["metadata"]["session_id"], FailedQuery.reason == "low_confidence",
        ).one()
    assert mirrored == {
        "trace_id": trace_id_of(result["message_id"]), "name": FAILED_QUERY, "value": "low_confidence",
        "score_id": f"failed-query-{row.id}", "data_type": "CATEGORICAL",
    }
