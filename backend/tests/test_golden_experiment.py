"""Day 26 (E3, Decision 3A): the tracer's dataset and experiment entry points, the golden experiment's
drill-down spans, its scores and the call plan — offline: fake Langfuse clients, an in-memory span exporter,
scripted Gemini replies. The live nesting under run_experiment was checked once in rag-dev (brief, step 1)."""
import json
import logging
import subprocess
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from langfuse.api import NotFoundError
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from app.core import tracing
from app.core.config import settings
from app.core.tracing import (
    ITEM_ID_KEY,
    NOOP_TRACER,
    DatasetRecord,
    ItemOutcome,
    ItemScore,
    LangfuseTracer,
    build_tracer,
)
from eval.generation.runner import generate_answer
from eval.golden import experiment
from eval.golden.runner import GoldenContext, evaluate_item
from eval.retrieval.generate_questions import DailyQuotaExhausted
from eval.retrieval.runner import _git_state
from tests.test_generation_eval import FAITH_REPLY, RELEVANCE_REPLY, _context
from tests.test_golden_runner import HISTORY, _coverage, _item, _stream, _StubCorpus

NOT_IN_CONTEXT_CLAIMS = json.dumps({"claims": [
    {"claim": "It was invented in 1997.", "evidence": "", "verdict": "not_in_context", "cited_source": "",
     "citation_supports": "no_citation"},
    {"claim": "It drops old state.", "evidence": "drops state", "verdict": "supported", "cited_source": "",
     "citation_supports": "no_citation"},
]})


@pytest.fixture(autouse=True)
def fresh_warning_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tracing, "_warned_operations", set())
    monkeypatch.setattr(logging.getLogger("rag_assistant"), "propagate", True)


@pytest.fixture
def make_tracer() -> Iterator[Any]:
    built: List[LangfuseTracer] = []

    def make(capture_content: bool = True) -> Tuple[LangfuseTracer, InMemorySpanExporter]:
        exporter, key = InMemorySpanExporter(), uuid.uuid4().hex
        tracer = build_tracer(settings.model_copy(update={
            "LANGFUSE_PUBLIC_KEY": f"pk-lf-test-{key}", "LANGFUSE_SECRET_KEY": SecretStr(f"sk-lf-test-{key}"),
            "LANGFUSE_CAPTURE_CONTENT": capture_content,
        }), span_exporter=exporter)
        assert isinstance(tracer, LangfuseTracer)
        built.append(tracer)
        return tracer, exporter

    yield make
    for tracer in built:
        tracer.shutdown()


def _spans(tracer: LangfuseTracer, exporter: InMemorySpanExporter) -> Dict[str, ReadableSpan]:
    tracer.flush()
    return {span.name: span for span in exporter.get_finished_spans()}


def _text(span: ReadableSpan) -> str:
    return json.dumps(dict(span.attributes or {}), default=str)


# ---------- fake Langfuse clients (the SDK's contract as the tracer uses it) ----------

class _Item:
    def __init__(self, item_id: str) -> None:
        self.id, self.dataset_id, self.metadata = item_id, "ds-1", {ITEM_ID_KEY: item_id}


class _Dataset:
    def __init__(self, ids: List[str]) -> None:
        self.items = [_Item(i) for i in ids]


class _FakeExperimentClient:
    """get_dataset + run_experiment like SDK 5.3: one item at a time, each task exception caught and
    logged by the SDK (never raised), evaluators called with the item's metadata."""

    def __init__(self, dataset_ids: List[str], fail_dataset: bool = False) -> None:
        self.dataset_ids, self.fail_dataset = dataset_ids, fail_dataset
        self.outputs: Dict[str, Any] = {}
        self.scores: Dict[str, List[Dict[str, Any]]] = {}
        self.failed: List[str] = []
        self.kwargs: Dict[str, Any] = {}

    def get_dataset(self, name: str) -> _Dataset:
        if self.fail_dataset:
            raise RuntimeError("network")
        return _Dataset(self.dataset_ids)

    def run_experiment(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        for item in kwargs["data"]:
            try:
                self.outputs[item.id] = kwargs["task"](item=item)
            except (DailyQuotaExhausted, tracing._SkippedAfterFailure):  # the SDK logs an item failure, goes on
                self.failed.append(item.id)
                continue
            self.scores[item.id] = [s for e in kwargs["evaluators"] for s in e(metadata=item.metadata, output=None)]
        return type("Result", (), {"experiment_id": "exp-1", "experiment_url": None})()


def _task(ran: List[str], fail_on: str = "") -> Any:
    def task(item_id: str) -> ItemOutcome:
        ran.append(item_id)
        if item_id == fail_on:
            raise DailyQuotaExhausted("quota")
        return ItemOutcome(output={"answer": f"answer {item_id}"}, scores=[ItemScore("coverage", 0.5, "NUMERIC", "points: 1 missing")])
    return task


def _run(tracer: Any, ids: List[str], task: Any) -> Any:
    return tracer.run_experiment(dataset="golden_v1", run_name="baseline-abc1234", description="d",
                                 metadata={"config": "baseline"}, item_ids=ids, task=task)


def test_the_noop_tracer_runs_every_item_locally_and_syncs_nothing() -> None:
    ran: List[str] = []
    report = _run(NOOP_TRACER, ["gs-01", "gs-02"], _task(ran))
    assert ran == ["gs-01", "gs-02"] and report.unlinked == ["gs-01", "gs-02"] and report.experiment_id is None
    assert NOOP_TRACER.sync_dataset("golden_v1", description="d", records=[]) == 0


def test_an_experiment_runs_through_the_sdk_with_scores_and_content_switched_output() -> None:
    client = _FakeExperimentClient(["gs-01", "gs-02"])
    tracer = LangfuseTracer(client, capture_content=False)  # type: ignore[arg-type]
    ran: List[str] = []

    report = _run(tracer, ["gs-02", "gs-01", "gs-99"], _task(ran))

    # Our order, one at a time; gs-99 is not in the dataset, so it ran locally (fail closed).
    assert ran == ["gs-02", "gs-01", "gs-99"] and report.unlinked == ["gs-99"] and report.experiment_id == "exp-1"
    assert [i.id for i in client.kwargs["data"]] == ["gs-02", "gs-01"] and client.kwargs["max_concurrency"] == 1
    assert client.outputs["gs-01"] == "[content off: 1 items]"  # the answer is content
    assert client.scores["gs-01"] == [{"name": "coverage", "value": 0.5, "data_type": "NUMERIC", "comment": "points: 1 missing"}]


def test_a_task_exception_stops_the_run_and_propagates_like_a_plain_loop() -> None:
    client = _FakeExperimentClient(["gs-01", "gs-02", "gs-03"])
    tracer = LangfuseTracer(client, capture_content=True)  # type: ignore[arg-type]
    ran: List[str] = []

    with pytest.raises(DailyQuotaExhausted):
        _run(tracer, ["gs-01", "gs-02", "gs-03"], _task(ran, fail_on="gs-02"))

    assert ran == ["gs-01", "gs-02"]  # gs-03 was never started: no call spent after the quota stop
    assert client.failed == ["gs-02", "gs-03"]


def test_an_unreachable_langfuse_runs_everything_locally_and_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    tracer = LangfuseTracer(_FakeExperimentClient([], fail_dataset=True), capture_content=True)  # type: ignore[arg-type]
    ran: List[str] = []
    with caplog.at_level(logging.WARNING, logger="rag_assistant.tracing"):
        report = _run(tracer, ["gs-01", "gs-02"], _task(ran))
    assert ran == ["gs-01", "gs-02"] and report.unlinked == ["gs-01", "gs-02"]
    assert caplog.text.count("Tracing: reading a dataset failed (RuntimeError)") == 1


class _FakeDatasetsApi:
    def get(self, dataset_name: str) -> None:
        raise NotFoundError(body={"message": "Dataset not found"})


class _FakeSyncClient:
    def __init__(self) -> None:
        self.api = type("Api", (), {"datasets": _FakeDatasetsApi()})()
        self.created: List[str] = []
        self.items: List[Dict[str, Any]] = []

    def create_dataset(self, *, name: str, description: str) -> None:
        self.created.append(name)

    def create_dataset_item(self, **kwargs: Any) -> None:
        self.items.append(kwargs)


def test_a_sync_creates_the_dataset_once_and_upserts_by_golden_id() -> None:
    client = _FakeSyncClient()
    tracer = LangfuseTracer(client, capture_content=True)  # type: ignore[arg-type]
    item = _item(id="gs-24", type="conversation", question="How does a GRU differ from it?", history=HISTORY)

    assert tracer.sync_dataset("golden_v1", description="d", records=experiment.records([item])) == 1

    assert client.created == ["golden_v1"]
    (synced,) = client.items
    assert synced["id"] == "gs-24" and synced["metadata"][ITEM_ID_KEY] == "gs-24"
    assert synced["input"]["history"] == [{"user": "What is an LSTM?", "assistant": HISTORY[0].assistant}]
    assert synced["expected_output"] == {"points": ["decides what to drop", "uses a sigmoid"], "relevant": [["DL_Unit5_RNN.pdf", 78]]}


def test_a_failed_sync_reports_zero() -> None:
    client = _FakeSyncClient()
    client.create_dataset_item = None  # type: ignore[assignment]
    tracer = LangfuseTracer(client, capture_content=True)  # type: ignore[arg-type]
    assert tracer.sync_dataset("golden_v1", description="d", records=[DatasetRecord("gs-01", {}, {}, {})]) == 0


# ---------- the drill-down: a low score opens a trace that shows why (owner, Day 26) ----------

def _traced(tmp_path: Path, tracer: Any, replies: List[str]) -> GoldenContext:
    return GoldenContext(_context(tmp_path, replies), _StubCorpus(), "baseline", tracer)  # type: ignore[arg-type]


def test_the_trace_holds_the_answer_the_generation_and_every_verdict(tmp_path: Path, make_tracer: Any) -> None:
    tracer, exporter = make_tracer(capture_content=True)
    _stream("It was invented in 1997 and drops old state.")
    ctx = _traced(tmp_path, tracer, [NOT_IN_CONTEXT_CLAIMS, RELEVANCE_REPLY, _coverage("present", "missing")])

    result = evaluate_item(ctx, _item())
    spans = _spans(tracer, exporter)

    assert {"served_retrieval", "answer", "eval_generation", "judge", "faithfulness", "relevance", "coverage"} <= set(spans)
    # No generation of any name: the Operations widgets select generations by name (TTFT) and by type (cost),
    # and can't filter on environment, so an experiment trace holds none.
    assert "generation" not in spans
    assert [s.name for s in spans.values() if s.attributes.get("langfuse.observation.type") == "generation"] == []
    assert spans["eval_generation"].parent.span_id == spans["answer"].context.span_id
    answer_call = dict(spans["eval_generation"].attributes)
    assert answer_call["langfuse.observation.type"] == "span"
    assert {"langfuse.observation.metadata.model", "langfuse.observation.metadata.usage",
            "langfuse.observation.metadata.first_token_ms"} <= set(answer_call)  # kept for the drill-down
    assert "langfuse.observation.model.name" not in answer_call  # no model on a span: nothing to price
    for name in ("faithfulness", "relevance", "coverage"):
        assert spans[name].parent.span_id == spans["judge"].context.span_id
    assert "It was invented in 1997 and drops old state." in _text(spans["answer"])
    faith = _text(spans["faithfulness"])
    assert "It was invented in 1997." in faith and "not_in_context" in faith and "0.5" in faith
    coverage = _text(spans["coverage"])
    assert "uses a sigmoid" in coverage and "missing" in coverage
    assert result.faithfulness == 0.5 and result.coverage == 0.5


def test_with_content_off_the_trace_keeps_labels_and_scores_but_no_text(tmp_path: Path, make_tracer: Any) -> None:
    tracer, exporter = make_tracer(capture_content=False)
    _stream("It was invented in 1997 and drops old state.")
    evaluate_item(_traced(tmp_path, tracer, [NOT_IN_CONTEXT_CLAIMS, RELEVANCE_REPLY, _coverage("present", "missing")]), _item())
    spans = _spans(tracer, exporter)

    text = json.dumps([_text(s) for s in spans.values()])
    assert "invented in 1997" not in text and "uses a sigmoid" not in text
    assert "not_in_context" in _text(spans["faithfulness"]) and "missing" in _text(spans["coverage"])


def test_a_cached_answer_makes_no_call_and_no_generation_span(tmp_path: Path, make_tracer: Any) -> None:
    tracer, exporter = make_tracer()
    _stream("An answer.")
    ctx = _context(tmp_path, [])
    assert generate_answer(ctx, {"current_user_text": "q"}, tracer) == "An answer."  # miss: one span
    assert generate_answer(ctx, {"current_user_text": "q"}, tracer) == "An answer."  # hit: none
    tracer.flush()
    assert [s.name for s in exporter.get_finished_spans()].count("eval_generation") == 1


# ---------- scores, run name, plan ----------

def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd, check=True,
                   capture_output=True)


def test_a_new_results_report_does_not_make_the_next_run_dirty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "eval" / "results").mkdir(parents=True)
    (tmp_path / "app" / "x.py").write_text("x = 1\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "init")
    monkeypatch.chdir(tmp_path)

    # The baseline run's report, uncommitted when vector_only started (Day 26): output, not code.
    (tmp_path / "eval" / "results" / "2026-12-23-golden-baseline.md").write_text("report\n", encoding="utf-8")
    assert _git_state()["dirty"] is False

    (tmp_path / "eval" / "runner.py").write_text("changed = True\n", encoding="utf-8")
    assert _git_state()["dirty"] is True

def test_scores_carry_labels_and_counts_never_text(tmp_path: Path) -> None:
    _stream("It was invented in 1997 and drops old state.")
    ctx = GoldenContext(_context(tmp_path, [NOT_IN_CONTEXT_CLAIMS, RELEVANCE_REPLY, _coverage("present", "missing")]),
                        _StubCorpus(), "baseline")  # type: ignore[arg-type]
    result = evaluate_item(ctx, _item())

    by_name = {s.name: s for s in experiment.scores(result)}

    assert set(by_name) == {"confidence", "grounding", "hit_at_5", "recall_at_5", "mrr_at_5", "faithfulness", "relevance", "coverage"}
    assert by_name["faithfulness"].comment == "pass 0 claims: 1 not_in_context, 1 supported"
    assert by_name["coverage"].comment == "points (majority): 1 present, 2 missing"
    assert by_name["grounding"].data_type == "CATEGORICAL" and by_name["relevance"].value == "full"
    assert "1997" not in json.dumps([s.comment for s in by_name.values()])

    result.type = "negative"
    assert "coverage" not in {s.name for s in experiment.scores(result)}  # not used for decisions
    result.error = "judge: failed"
    assert {s.name for s in experiment.scores(result)} == {"confidence", "grounding", "hit_at_5", "recall_at_5", "mrr_at_5"}


def test_the_plan_counts_uncached_answers_and_verdicts_without_calling(tmp_path: Path) -> None:
    _stream("It drops old state.")
    ctx = GoldenContext(_context(tmp_path, [FAITH_REPLY, RELEVANCE_REPLY, _coverage("present", "present")]),
                        _StubCorpus(), "baseline")  # type: ignore[arg-type]
    item = _item()

    before = experiment.plan(ctx, [item])
    assert (before.answers, before.judge_calls, before.gemini_calls) == (1, 3, 4)
    evaluate_item(ctx, item)  # pays for the answer and the three verdicts
    calls = ctx.eval.judge.api_calls

    after = experiment.plan(ctx, [item])
    assert (after.answers, after.judge_calls) == (0, 0) and ctx.eval.judge.api_calls == calls
    three = experiment.plan(GoldenContext(replace(ctx.eval, replicas=3), ctx.corpus, "baseline"), [item])
    assert three.judge_calls == 6  # passes 1 and 2 are not cached yet
    # 15 fixed + 8 for the one sub-query + 3 judge spans; 2 + 3 + 2 + 1 scores; 1 trace.
    assert (after.observations, after.scores, after.langfuse_units) == (26, 8, 35)
