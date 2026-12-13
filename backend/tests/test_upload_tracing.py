"""Day 23 (O1): the upload and concept-map traces, through the real routes.

Same setup as test_chat_tracing.py: a real Langfuse client exporting into memory. The exact span
counts are asserted on purpose: they are the Langfuse units each operation costs (brief, "Sampling and
quota"), so a change that adds spans shows up here.
"""
import json
from typing import Any, Tuple

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import text

from app.core.tracing import LangfuseTracer
from app.db.session import SessionLocal
from tests.conftest import Account
from tests.fakes import FakeGemini
from tests.test_api_smoke import upload
from tests.test_chat_tracing import attribute_text, forget_so_far, names_under, root_of, traced, traces  # noqa: F401
from tests.test_concept_maps import concept_reply, generate

UPLOAD_STEPS = {"store", "parse_chunk", "reuse_lookup", "embed", "write_chunks"}


def chunk_texts(document_id: int) -> list[str]:
    with SessionLocal() as db:
        rows = db.execute(text("SELECT text FROM document_chunks WHERE document_id = :d"), {"d": document_id})
        return [row[0] for row in rows]


def test_a_new_upload_is_one_trace_with_its_indexing_steps_and_no_document_text(
    client: Any, account: Account, traced: Tuple[LangfuseTracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = traced
    uploaded = upload(client, account)
    assert uploaded.status_code == 200

    (spans,) = traces(tracer, exporter)
    root = root_of(spans)
    assert root.name == "upload"
    assert set(names_under(spans, root)) == UPLOAD_STEPS
    assert len(spans) == 6  # 6 observations + 1 trace = 7 Langfuse units per new upload

    user_id = client.get("/me", headers=account.headers).json()["id"]
    assert root.attributes["user.id"] == str(user_id)
    output = json.loads(root.attributes["langfuse.observation.output"])
    assert output["status"] == "new" and output["chunks_indexed"] > 0
    embed = next(s for s in spans if s.name == "embed")
    assert embed.attributes["langfuse.observation.type"] == "embedding"

    exported = attribute_text(spans)
    texts = chunk_texts(uploaded.json()["document_id"])
    assert texts
    for chunk in texts:  # not even a piece of the document's text leaves in an upload trace
        assert chunk[:40] not in exported
    assert account.email not in exported and account.token not in exported


def test_an_unchanged_reupload_traces_only_the_store_step(
    client: Any, account: Account, traced: Tuple[LangfuseTracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = traced
    assert upload(client, account).status_code == 200
    forget_so_far(tracer, exporter)

    assert upload(client, account).json()["status"] == "unchanged"
    (spans,) = traces(tracer, exporter)
    assert names_under(spans, root_of(spans)) == ["store"]
    assert len(spans) == 2  # 3 units


def test_a_refused_upload_is_a_warning_with_its_http_status(
    client: Any, account: Account, traced: Tuple[LangfuseTracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = traced
    refused = client.post(
        "/upload", headers=account.headers, data={"project_id": "987654321"},
        files={"file": ("notes.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert refused.status_code == 404

    (spans,) = traces(tracer, exporter)
    root = root_of(spans)
    assert root.attributes["langfuse.observation.level"] == "WARNING"  # the request was wrong, not the app
    assert root.attributes["langfuse.observation.status_message"] == "HTTP 404"


def test_a_documents_only_concept_map_trace_nests_retrieval_and_counts_the_extraction(
    client: Any, account: Account, gemini: FakeGemini, traced: Tuple[LangfuseTracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = traced
    assert upload(client, account).status_code == 200
    forget_so_far(tracer, exporter)
    gemini.replies.append(concept_reply("D1"))

    assert generate(client, account).status_code == 200
    (spans,) = traces(tracer, exporter)
    root = root_of(spans)

    assert root.name == "concept_map"
    under_root = set(names_under(spans, root))
    assert {"l1_cache", "embed_query", "vector_search", "keyword_search", "fusion", "rerank", "extract_concepts"} <= under_root
    assert "web_search" not in under_root  # documents only
    extract = next(s for s in spans if s.name == "extract_concepts")
    assert extract.attributes["langfuse.observation.type"] == "generation"
    counts = json.loads(extract.attributes["langfuse.observation.output"])
    assert counts["nodes"] > 0 and counts["off_topic"] is False
    assert "definition" not in attribute_text(spans)  # counts only: no node text, no prompt
    # Day 24: the extraction call's token usage, as exclusive Langfuse buckets.
    usage = json.loads(extract.attributes["langfuse.observation.usage_details"])
    assert usage["input"] > 0 and usage["output"] > 0
    assert json.loads(extract.attributes["langfuse.observation.metadata.usage"]) == "reported"


def test_an_off_topic_map_is_a_warning_not_an_error(
    client: Any, account: Account, gemini: FakeGemini, traced: Tuple[LangfuseTracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = traced
    assert upload(client, account).status_code == 200
    forget_so_far(tracer, exporter)
    gemini.replies.append(json.dumps({"topic": "French Revolution", "off_topic": True, "nodes": [], "edges": []}))

    assert generate(client, account, topic="French Revolution").status_code == 422
    (spans,) = traces(tracer, exporter)
    root = root_of(spans)
    # Set by the service before raising, and kept: the exception class would have said ERROR.
    assert root.attributes["langfuse.observation.level"] == "WARNING"
    assert root.attributes["langfuse.observation.status_message"] == "off topic"
