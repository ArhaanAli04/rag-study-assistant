"""The CI retrieval gate and the cache-threshold report (Day 27)."""
from pathlib import Path
from typing import Dict, List

import numpy as np
import pytest

from app.db.session import SessionLocal
from app.retrieval.embeddings import EmbeddingError, EmbeddingService
from eval import cache_threshold
from eval.cache_threshold import Pair, Scored
from eval.gate import runner as gate
from eval.gate.runner import GateError, GateResult, QuestionScore, ReplayEmbeddings
from tests.fakes import FakeGenaiClient


def result(*recalls: float) -> GateResult:
    return GateResult([QuestionScore(f"q-{n}", "?", r, r, []) for n, r in enumerate(recalls)])


@pytest.mark.parametrize("now, expected", [
    ((1.0, 0.8), "pass"),
    ((1.0, 0.7), "pass"),  # exactly the tolerance
    ((1.0, 0.68), "fail"),
    ((1.0, 0.9), "stale"),  # better passes, with a warning to raise the baseline
])
def test_verdict(now: tuple[float, ...], expected: str) -> None:
    assert gate.verdict(result(*now), gate.baseline_of(result(1.0, 0.8))) == expected


@pytest.mark.parametrize("now, expected", [(0.65, "pass"), (0.64, "fail")])
def test_worse_ranking_fails_even_when_recall_holds(now: float, expected: str) -> None:
    # B8: fusing the vector half backwards kept every page in the top 5 and only pushed them down.
    baseline = gate.baseline_of(GateResult([QuestionScore("q-0", "?", 1.0, 0.75, [])]))
    this_run = GateResult([QuestionScore("q-0", "?", 1.0, now, [])])

    assert gate.verdict(this_run, baseline) == expected
    report = gate.render(this_run, baseline, "fail")
    assert "| 0.950 |" in report and "| 0.650 |" in report  # each metric's block line


def test_a_baseline_for_other_questions_is_refused() -> None:
    # Dropping a hard question would otherwise raise the mean and hide a loss.
    with pytest.raises(GateError, match="other questions"):
        gate.verdict(result(1.0), gate.baseline_of(result(1.0, 0.8)))


def test_the_question_set_is_large_enough_for_the_tolerance() -> None:
    # With 17 questions, one lost page moved Recall@5 by more than the tolerance (q-14, Day 28).
    questions = gate.load_questions(gate.QUESTIONS_PATH)

    assert 1 / len(questions) < gate.RECALL_TOLERANCE < 2 / len(questions)
    # Exact terms (x-NN) are what keyword search is for; without them a set always favours the vector half.
    assert sum(q.id.startswith("x-") for q in questions) >= 6


def test_a_missing_vector_stops_the_gate_instead_of_degrading_to_keyword_search() -> None:
    with pytest.raises(GateError, match="eval.gate record") as caught:
        ReplayEmbeddings({}).embed_texts(["a new chunk"])
    # hybrid_retrieve catches EmbeddingError and goes on with keyword search alone.
    assert not isinstance(caught.value, EmbeddingError)


def test_recorded_vectors_replay_the_same_result(tmp_path: Path) -> None:
    recorder = gate.RecordingEmbeddings(EmbeddingService(FakeGenaiClient()))  # type: ignore[arg-type]
    live = gate.evaluate(recorder, SessionLocal)
    gate.save_vectors(recorder.vectors, tmp_path / "vectors.npz")

    replayed = gate.evaluate(ReplayEmbeddings(gate.load_vectors(tmp_path / "vectors.npz")), SessionLocal)

    assert replayed == live
    assert len(live.questions) == len(gate.load_questions(gate.QUESTIONS_PATH))


class PlaneEmbedder(EmbeddingService):
    """Each text's vector is given, so the cosines are known."""

    def __init__(self, angles: Dict[str, float]) -> None:
        self.angles = angles

    def embed_texts(self, texts: List[str]) -> np.ndarray:
        return np.array([[np.cos(self.angles[t]), np.sin(self.angles[t])] for t in texts])


def test_scores_are_cosines_of_the_raw_questions() -> None:
    [scored] = cache_threshold.score([Pair("s-1", "same", "What?", "what")], PlaneEmbedder({"What?": 0.0, "what": np.pi / 3}))

    assert scored.similarity == pytest.approx(0.5)


def test_the_threshold_sits_a_margin_above_the_closest_different_pair() -> None:
    scored = [
        Scored(Pair("s-1", "same", "a", "b"), 0.97), Scored(Pair("s-2", "same", "c", "d"), 0.905),
        Scored(Pair("d-1", "different", "e", "f"), 0.90), Scored(Pair("d-2", "different", "g", "h"), 0.70),
        Scored(Pair("c-1", "context", "why", "why?"), 0.999),  # never moves the threshold
    ]

    assert cache_threshold.chosen_threshold(scored) == pytest.approx(0.91)
    assert cache_threshold.at(scored, 0.91) == (1, 0)
    assert cache_threshold.at(scored, 0.80) == (2, 1)
    report = cache_threshold.render(scored, "2026-12-26")
    assert "1 of 2 same-intent pairs (0.50)" in report and "1 of 1 would hit" in report


def test_the_committed_pairs_follow_the_owners_labels() -> None:
    pairs = {p.id: p for p in cache_threshold.load_pairs()}

    counts = {label: sum(1 for p in pairs.values() if p.label == label) for label in ("same", "different", "context")}
    assert counts == {"same": 27, "different": 43, "context": 10}
    # "same" only if each stored answer would fully answer the other: the cache can't see the order.
    assert {pairs[i].label for i in ("s-02", "s-04", "s-29", "d-01", "d-05")} == {"different"}
