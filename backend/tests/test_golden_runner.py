"""Day 26 (E3): the golden runner, the coverage judge (cov-v1) and judge replicas — offline, with a stub
retrieval service and scripted Gemini replies."""
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from app.db.scope import DocumentScope
from app.generation.llm_client import LLMClient, judge_material
from eval.generation import metrics
from eval.generation.answer_cache import ResultCache
from eval.generation.citations import chunks_from_context_pages
from eval.generation.judge import CoverageVerdict, Judge, JudgeFailure, coverage_problem
from eval.generation.runner import EvalContext, evaluate_question, replica_block
from eval.golden.__main__ import SPOTCHECK_MIX, exit_code, pick_spotcheck, render_spotcheck
from eval.golden.dataset import GoldenItem, Turn
from eval.golden.runner import (
    HISTORY_LABEL,
    GoldenContext,
    GoldenResult,
    GoldenRun,
    aggregate,
    evaluate_item,
    faithfulness_material,
    judged_question,
    render_markdown,
    rerender,
    run,
    write_results,
)
from eval.retrieval.dataset import RelevantPage
from tests.fakes import FakeGenaiClient
from tests.test_generation_eval import (
    FAITH_REPLY,
    QUESTION,
    RELEVANCE_REPLY,
    _chunk,
    _context,
    _ScriptedClient,
)

NOT_IN_CONTEXT_REPLY = json.dumps({"claims": [{
    "claim": "GRUs were invented in 1997.", "evidence": "", "verdict": "not_in_context",
    "cited_source": "", "citation_supports": "no_citation",
}]})
PARTIAL_RELEVANCE_REPLY = json.dumps({"reason": "Only one part.", "label": "partial"})


def _coverage(*verdicts: str) -> str:
    return json.dumps({"points": [
        {"index": i, "verdict": v, "evidence": "quote" if v != "missing" else ""} for i, v in enumerate(verdicts, start=1)
    ]})


def _item(**overrides: Any) -> GoldenItem:
    fields: Dict[str, Any] = dict(
        id="gs-01", type="single", question="What does an LSTM's forget gate do?", history=(), mode="quick",
        scope="all", relevant=(RelevantPage("DL_Unit5_RNN.pdf", 78),),
        expected_points=("decides what to drop", "uses a sigmoid"), source="written",
    )
    fields.update(overrides)
    return GoldenItem(**fields)


HISTORY = (Turn("What is an LSTM?", "A gated recurrent network with a long-term cell state."),)


class _StubCorpus:
    def scope(self, name: str) -> DocumentScope:
        assert name in ("all", "single_doc")
        return DocumentScope.all() if name == "all" else DocumentScope.project(7)


def _golden(tmp_path: Path, replies: List[str], replicas: int = 1, llm: Optional[LLMClient] = None) -> GoldenContext:
    ctx = _context(tmp_path, replies, llm)
    return GoldenContext(replace(ctx, replicas=replicas), _StubCorpus(), "baseline")  # type: ignore[arg-type]


def _stream(*texts: str) -> None:
    FakeGenaiClient.gemini.reset()
    for text in texts:
        FakeGenaiClient.gemini.streams.append([text])


# ---------- point 1 (owner): scripted history counts as support ----------

def test_a_multi_turn_items_judges_see_the_labelled_history_and_a_single_turn_item_gets_judge_material(tmp_path: Path) -> None:
    single, follow_up = _item(), _item(id="gs-24", type="conversation", question="How does a GRU differ from it?", history=HISTORY)
    chunks = [_chunk()]

    # Without history: byte-identical to the generation eval's material, so verdicts share its cache.
    assert faithfulness_material(single, chunks) == judge_material(chunks, single.question)
    assert judged_question(single) == single.question

    material = faithfulness_material(follow_up, chunks)
    assert material.startswith(HISTORY_LABEL) and "counts as support" in HISTORY_LABEL
    assert "Student: What is an LSTM?\nAssistant: A gated recurrent network" in material
    assert material.endswith(judge_material(chunks, follow_up.question))
    assert judged_question(follow_up).endswith("Current question: How does a GRU differ from it?")


def test_every_judge_call_of_a_follow_up_carries_the_history(tmp_path: Path) -> None:
    _stream("A GRU has two gates [Source: DL_Unit5_RNN.pdf, Page 78].")
    ctx = _golden(tmp_path, [FAITH_REPLY, RELEVANCE_REPLY, _coverage("present", "partial")])
    item = _item(id="gs-24", type="conversation", question="How does a GRU differ from it?", history=HISTORY)

    result = evaluate_item(ctx, item)

    faith_prompt, relevance_prompt, coverage_prompt = ctx.eval.judge.client.models.prompts
    for prompt in (faith_prompt, relevance_prompt, coverage_prompt):
        assert "Student: What is an LSTM?" in prompt
    assert "1. decides what to drop\n2. uses a sigmoid" in coverage_prompt
    assert (result.coverage, result.point_verdicts, result.point_evidence) == (0.75, [["present", "partial"]], ["quote", "quote"])
    assert result.error is None and result.faithfulness == 1.0


# ---------- retrieval metrics only where retrieval can miss ----------

def test_retrieval_metrics_skip_negatives_and_items_answered_from_history(tmp_path: Path) -> None:
    _stream("The forget gate drops state.", "Not in your notes.", "We discussed the gates.")
    ctx = _golden(tmp_path, [], llm=None)
    ctx.eval.judge.client.models.default = None  # replies set per call below
    ctx.eval.judge.client.models.replies = [
        FAITH_REPLY, RELEVANCE_REPLY, _coverage("present", "present"),
        json.dumps({"claims": []}), json.dumps({"reason": "declines", "label": "refusal"}), _coverage("present"),
        FAITH_REPLY, RELEVANCE_REPLY, _coverage("present"),
    ]
    scored = evaluate_item(ctx, _item())
    # Distinct questions: the same question would replay the first answer (and its verdicts) from the cache.
    negative = evaluate_item(ctx, _item(
        id="gs-33", type="negative", question="Who won the 1998 World Cup?", relevant=(),
        expected_points=("says the notes don't cover it",),
    ))
    summary_turn = evaluate_item(ctx, _item(
        id="gs-25", type="conversation", question="Summarize what we discussed.", history=HISTORY,
        retrieval_scored=False, expected_points=("covers the gates",),
    ))

    assert (scored.hit_at_5, scored.recall_at_5, scored.mrr_at_5) == (1.0, 1.0, 1.0)
    assert (negative.hit_at_5, negative.context_hit) == (None, None)
    assert negative.faithfulness is None and negative.relevance == "refusal"  # no claims → no score
    assert summary_turn.hit_at_5 is None and summary_turn.context_hit is True  # still judged in full

    block = aggregate([scored, negative, summary_turn], replicas=1)["overall"]
    assert (block["retrieval_scored"], block["hit_at_5"]) == (1, 1.0)


# ---------- replicas (Decision 6, amended) ----------

def test_three_passes_give_median_scores_majority_relevance_and_report_every_split(tmp_path: Path) -> None:
    _stream("The forget gate drops state [Source: DL_Unit5_RNN.pdf, Page 78].")
    ctx = _golden(tmp_path, [
        FAITH_REPLY, RELEVANCE_REPLY, _coverage("present", "missing"),
        NOT_IN_CONTEXT_REPLY, PARTIAL_RELEVANCE_REPLY, _coverage("present", "present"),
        FAITH_REPLY, RELEVANCE_REPLY, _coverage("present", "missing"),
    ], replicas=3)

    result = evaluate_item(ctx, _item())

    assert result.faithfulness_replicas == [1.0, 0.0, 1.0] and result.faithfulness == 1.0  # median
    assert result.faithfulness_labels == ["supported", "not_in_context", "supported"]
    assert (result.relevance_labels, result.relevance) == (["full", "partial", "full"], "full")
    assert result.coverage_replicas == [0.5, 1.0, 0.5] and result.coverage == 0.5
    assert result.point_majority == ["present", "missing"]

    summary = aggregate([result], replicas=3)
    assert {(s["dimension"], s["agreement"]) for s in summary["splits"]} == {
        ("faithfulness", "majority"), ("relevance", "majority"), ("coverage point 2", "majority"),
    }
    assert summary["gate"]["decision_grade"] is True
    assert aggregate([result], replicas=1)["gate"]["decision_grade"] is False


def test_the_generation_eval_takes_replicas_too_and_one_pass_is_unchanged(tmp_path: Path) -> None:
    _stream("The forget gate discards old state [Source: DL_Unit5_RNN.pdf, Page 78].")
    one = evaluate_question(_context(tmp_path / "a", [FAITH_REPLY, RELEVANCE_REPLY]), QUESTION)
    assert (one.faithfulness, one.relevance, one.faithfulness_labels) == (1.0, "full", ["supported"])

    _stream("The forget gate discards old state [Source: DL_Unit5_RNN.pdf, Page 78].")
    ctx: EvalContext = replace(_context(tmp_path / "b", [
        FAITH_REPLY, RELEVANCE_REPLY, NOT_IN_CONTEXT_REPLY, PARTIAL_RELEVANCE_REPLY,
        NOT_IN_CONTEXT_REPLY, PARTIAL_RELEVANCE_REPLY,
    ]), replicas=3)
    three = evaluate_question(ctx, QUESTION)

    assert (three.faithfulness, three.relevance) == (0.0, "partial")  # 2 of 3 passes
    assert len(three.claims) == 1 and three.claims[0]["verdict"] == "supported"  # pass 0's claims
    assert replica_block([three])["faithfulness"] == [
        {"id": "g-1", "passes": ["supported", "not_in_context", "not_in_context"], "agreement": "majority"},
    ]


# ---------- cov-v1 ----------

def test_a_coverage_verdict_must_number_every_point_once_or_it_is_retried(tmp_path: Path) -> None:
    assert coverage_problem(CoverageVerdict.model_validate_json(_coverage("present", "missing")), 2) is None
    assert coverage_problem(CoverageVerdict.model_validate_json(_coverage("present")), 2) == "point indices [1], expected 1..2"

    judge = Judge(_ScriptedClient([_coverage("present"), _coverage("missing", "present")]),  # type: ignore[arg-type]
                  ResultCache(tmp_path / "c.sqlite"), sleep=lambda _: None)
    verdict = judge.coverage("q", ["a", "b"], "answer")
    assert [p.verdict for p in verdict.points] == ["missing", "present"] and judge.api_calls == 2

    with pytest.raises(JudgeFailure, match="point indices"):
        Judge(_ScriptedClient([], default=_coverage("present")), ResultCache(tmp_path / "d.sqlite"),  # type: ignore[arg-type]
              sleep=lambda _: None).coverage("q", ["a", "b"], "answer")


def test_coverage_counts_a_partial_point_as_half() -> None:
    assert metrics.coverage_score(["present", "partial", "missing", "present"]) == 0.625
    assert metrics.median_of([None, 0.5, 1.0, 0.0]) == 0.5 and metrics.median_of([None]) is None


# ---------- the run, the report and the spot check ----------

def test_a_run_writes_ids_and_numbers_only_and_lists_the_watch_item(tmp_path: Path) -> None:
    _stream("Amdahl's law limits speedup [Source: DL_Unit5_RNN.pdf, Page 78].")
    ctx = _golden(tmp_path, [FAITH_REPLY, RELEVANCE_REPLY, _coverage("present", "present")])
    result = run(ctx, [_item(id="gs-19")], {"dataset": {"path": "golden_v1.jsonl", "sha256": "0" * 64, "items": 1}})

    report = render_markdown(result)
    assert "| gs-19 | single | quick | all | strict |" in report
    assert "gs-19: point 3's formula was rebuilt" in report
    assert "Amdahl's law limits speedup" not in report  # answers stay in the gitignored JSON
    assert "**trusted**: owner spot check 2026-12-19" in report and "screening only" in report


def _result(item_id: str, item_type: str, grounding: str, faithfulness: Optional[float], confidence: float = 50.0) -> GoldenResult:
    return GoldenResult(
        id=item_id, type=item_type, mode="quick", scope="all", source="written", grounding=grounding,
        confidence=confidence, served_pages=[], context_pages=[], context_hit=None, hit_at_5=None, recall_at_5=None,
        mrr_at_5=None, faithfulness=faithfulness, faithfulness_replicas=[faithfulness], relevance="full",
        relevance_labels=["full"], coverage=1.0, coverage_replicas=[1.0], point_verdicts=[["present"]],
    )


def test_exit_codes_separate_below_the_gate_from_incomplete() -> None:
    def code(rows: List[GoldenResult], complete: bool = True, fail_on_gate: bool = True) -> int:
        return exit_code(GoldenRun({}, aggregate(rows, 1), rows, complete), fail_on_gate)

    good, bad = _result("gs-01", "single", "strict", 1.0), _result("gs-02", "single", "strict", 0.2)
    for row in (good, bad):
        row.claims = [{"verdict": "supported"}]
    no_verdict = replace(good, id="gs-03", error="judge: no valid verdict")

    assert code([good]) == 0
    assert code([bad]) == 3
    assert code([bad], fail_on_gate=False) == 0
    assert code([good, no_verdict]) == 2, "the gate ignores items without a verdict"
    assert code([good], complete=False, fail_on_gate=False) == 2


def test_faithfulness_where_general_knowledge_is_allowed_is_kept_out_of_the_grounded_average() -> None:
    rows = [
        _result("gs-01", "single", "strict", 1.0),
        _result("gs-02", "single", "none", 0.0),     # "none": general knowledge allowed
        _result("gs-33", "negative", "loose", 0.0),  # a negative at loose: still allowed
    ]

    block = aggregate(rows, replicas=1)["overall"]

    assert block["faithfulness"] == 1.0
    assert block["faithfulness_general_knowledge"] == 0.0


def test_items_exactly_on_a_grounding_threshold_are_listed() -> None:
    rows = [_result("gs-34", "negative", "loose", None, 30.0), _result("gs-01", "single", "strict", 1.0, 70.0),
            _result("gs-02", "single", "loose", 1.0, 30.1)]

    at = aggregate(rows, replicas=1)["confidence"]["at_threshold"]

    assert [(x["id"], x["grounding"]) for x in at] == [("gs-34", "loose"), ("gs-01", "strict")]


def test_negatives_coverage_is_reported_apart_and_kept_out_of_the_slice_average() -> None:
    rows = [_result("gs-01", "single", "strict", 1.0), _result("gs-33", "negative", "strict", None)]
    rows[0].coverage, rows[1].coverage = 0.8, 0.5

    block = aggregate(rows, replicas=1)

    assert (block["overall"]["coverage"], block["overall"]["coverage_negatives"]) == (0.8, 0.5)
    assert block["by_type"]["negative"]["coverage"] is None


def test_a_rerender_recounts_citations_from_the_stored_answer_and_context_labels(tmp_path: Path) -> None:
    _stream("France won 3-0 [Web: en.wikipedia.org/wiki/1998_FIFA_World_Cup_Final].")
    ctx = _golden(tmp_path, [json.dumps({"claims": []}), RELEVANCE_REPLY, _coverage("present", "present")])
    first = run(ctx, [_item(id="gs-40", type="negative", relevant=())], {"dataset": {"path": "g", "sha256": "0" * 64, "items": 1}})
    assert first.results[0].citations["fabricated"] == 1  # counted right at run time
    json_path, _ = write_results(first, tmp_path / "results", label="t")
    stored = json.loads(json_path.read_text(encoding="utf-8"))
    stored["results"][0]["citations"] = {"total": 1, "valid": 0, "fabricated": 0, "malformed": 1}  # the old count
    json_path.write_text(json.dumps(stored), encoding="utf-8")

    _, md_path = rerender(json_path)

    assert json.loads(json_path.read_text(encoding="utf-8"))["summary"]["citations"]["fabricated"] == 1
    assert "0 valid, 1 fabricated, 0 malformed of 1" in md_path.read_text(encoding="utf-8")
    assert chunks_from_context_pages(["BCT mod2,3,6.pdf p23", "web:https://x.org/a"]) == [
        {"metadata": {"source_type": "local", "file_name": "BCT mod2,3,6.pdf", "page_num": 23}},
        {"metadata": {"source_type": "web", "url": "https://x.org/a"}},
    ]


def test_render_rebuilds_a_run_from_its_stored_passes(tmp_path: Path) -> None:
    _stream("Amdahl's law limits speedup [Source: DL_Unit5_RNN.pdf, Page 78].")
    ctx = _golden(tmp_path, [FAITH_REPLY, RELEVANCE_REPLY, _coverage("present", "present")])
    first = run(ctx, [_item(id="gs-19")], {"dataset": {"path": "golden_v1.jsonl", "sha256": "0" * 64, "items": 1}})
    json_path, _ = write_results(first, tmp_path / "results", label="t")
    stored = json.loads(json_path.read_text(encoding="utf-8"))
    stored["summary"] = {}  # as if written by an older aggregate
    json_path.write_text(json.dumps(stored), encoding="utf-8")

    _, md_path = rerender(json_path)

    rebuilt = json.loads(json_path.read_text(encoding="utf-8"))
    assert rebuilt["summary"] == first.summary and rebuilt["results"][0]["point_majority"] == ["present", "present"]
    assert md_path.read_text(encoding="utf-8") == render_markdown(first)


def test_the_spot_check_draws_the_agreed_mix_with_a_fixed_seed() -> None:
    types = [t for t, n in SPOTCHECK_MIX.items() for _ in range(n + 3)]
    results = [{"id": f"gs-{i:02d}", "type": t, "error": None} for i, t in enumerate(types, start=1)]

    first, second = pick_spotcheck(results), pick_spotcheck(results)
    assert first == second and len(first) == 10
    assert {t: sum(1 for r in first if r["type"] == t) for t in SPOTCHECK_MIX} == SPOTCHECK_MIX


def test_the_spot_check_sheet_shows_every_pass_the_majority_and_the_answer() -> None:
    item = _item(id="gs-24", type="conversation", question="How does a GRU differ from it?", history=HISTORY)
    row = {
        "id": "gs-24", "type": "conversation", "grounding": "loose", "error": None, "answer": "Two gates.",
        "point_verdicts": [["present", "missing"], ["present", "partial"], ["present", "missing"]],
        "point_majority": ["present", "missing"], "point_evidence": ["Two gates", ""],
        "coverage": 0.5, "coverage_replicas": [0.5, 0.75, 0.5],
    }

    sheet = render_spotcheck("r.json", [row], {"gs-24": item})

    assert "| 2 | uses a sigmoid | missing / partial / missing → **missing** | – |" in sheet
    assert "Student: What is an LSTM?" in sheet and "Two gates." in sheet
