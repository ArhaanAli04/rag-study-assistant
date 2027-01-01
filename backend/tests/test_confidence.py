"""B2: retrieval confidence lives on one 0–100 scale. Since Day 26 it is the fitted probability that the user's
documents hold the answer (confidence.score_from_signals), from raw signals that min-max normalisation can't
hide; the keyword / example heuristic only decides the web result count (Decision 7A), and web pages ground a
turn loose at most (Decision 9)."""
import logging
from typing import Any, Dict, List

import pytest
from tavily.errors import UsageLimitExceededError

from app.db.scope import DocumentScope
from app.retrieval import confidence as conf
from app.retrieval.retrieval_service import RetrievalService
from app.services.caches.query_cache import QueryCache
from app.services.caches.web_cache import WebCache
from tests.fakes import FakeChunkSearch, FakeEmbedder, FakeRedis

QUERY = "explain photosynthesis chlorophyll"
WORLD_CUP = "who won the 2022 football world cup"
ON_TOPIC = "Photosynthesis uses chlorophyll to turn light into chemical energy."
OFF_TOPIC = "The French Revolution began in 1789."


def signals(cosine: float, margin: float = 0.0, keyword: float = 0.0, candidates: int = 5) -> conf.RetrievalSignals:
    return conf.RetrievalSignals(best_cosine=cosine, best_keyword=keyword, cosine_margin=margin, vector_candidates=candidates)


def chunks(cosines: List[float], text: str = ON_TOPIC) -> FakeChunkSearch:
    return FakeChunkSearch(vector=[
        {"score": c, "text": text, "metadata": {"file_name": "notes.pdf", "page_num": 1, "chunk_index": i}}
        for i, c in enumerate(cosines)
    ])


def _service(search: FakeChunkSearch, web: bool = False) -> RetrievalService:
    redis_stub = FakeRedis()
    return RetrievalService(
        FakeEmbedder(), search, QueryCache(redis_stub), WebCache(redis_stub),  # type: ignore[arg-type]
        web_search_enabled=web, l1_cache_enabled=False,
    )


def _retrieve(service: RetrievalService, query: str = QUERY) -> Dict[str, Any]:
    return service.hybrid_retrieve(query, user_id="1", doc_version=0, scope=DocumentScope.all(), top_k=5)


# ---------- the signals ----------

def test_signals_are_raw_scores_and_the_margin_needs_a_full_top_5() -> None:
    s = conf.signals_from([0.62, 0.81, 0.70, 0.66, 0.64, 0.60], [0.4, 1.2])
    assert (s.best_cosine, s.best_keyword, s.vector_candidates) == (0.81, 1.2, 6)
    assert s.cosine_margin == pytest.approx(0.81 - 0.62)  # best − the 5th best
    for n in (1, 2, 4):
        assert conf.signals_from([0.9, 0.3, 0.2, 0.1][:n], []).cosine_margin == 0.0  # not measurable
    assert conf.signals_from([], []) == signals(0.0, candidates=0)


def test_the_score_rises_with_the_cosine_and_the_margin() -> None:
    by_cosine = [conf.score_from_signals(signals(c, margin=0.05, keyword=0.8)) for c in (0.5, 0.6, 0.7, 0.8, 0.9)]
    by_margin = [conf.score_from_signals(signals(0.75, margin=m, keyword=0.8)) for m in (0.0, 0.02, 0.05, 0.1)]
    assert by_cosine == sorted(by_cosine) and by_margin == sorted(by_margin)
    assert all(conf.CONFIDENCE_MIN <= s < conf.CONFIDENCE_MAX for s in by_cosine + by_margin)


def test_an_exact_hit_is_strict() -> None:
    assert conf.grounding_level(conf.score_from_signals(signals(0.80, margin=0.08, keyword=1.0))) == "strict"


# ---------- small scopes (owner condition 1): never strict below MARGIN_RANK candidates ----------

@pytest.mark.parametrize("candidates", [1, 2, 4])
def test_fewer_than_five_candidates_never_score_strict(candidates: int) -> None:
    # Even a perfect cosine and an impossible margin: the margin isn't used, and the cosine-only score is
    # scaled to stay under the strict threshold.
    best = conf.score_from_signals(signals(1.0, margin=1.0, keyword=10.0, candidates=candidates))
    assert conf.grounding_level(best) != "strict"
    assert best < conf.GROUNDING_STRICT_MIN
    off_topic = conf.score_from_signals(signals(0.55, keyword=0.2, candidates=candidates))
    assert conf.grounding_level(off_topic) == "none"


@pytest.mark.parametrize("cosines", [[0.58], [0.58, 0.31], [0.58, 0.52, 0.40, 0.31], [0.62, 0.55, 0.45, 0.38, 0.30]])
def test_an_off_topic_question_in_a_small_scope_is_never_strict(cosines: List[float]) -> None:
    # 1, 2, 4 and 5 chunks of one unrelated document: a few chunks spread widely, so the margin is large
    # (0.32 with five). The cosine guard keeps it out of strict: strict needs a cosine above every negative seen.
    result = _retrieve(_service(chunks(cosines, OFF_TOPIC)), WORLD_CUP)
    assert result["signals"]["vector_candidates"] == len(cosines)
    assert conf.grounding_level(result["confidence"]) != "strict"


def test_the_world_cup_on_one_small_document_is_not_grounded_and_is_logged() -> None:
    # The Day 16 repro: one small document, an unrelated question → "none", below the failed-query line.
    result = _retrieve(_service(chunks([0.55, 0.50, 0.30], OFF_TOPIC)), WORLD_CUP)
    assert conf.grounding_level(result["confidence"]) == "none"
    assert result["confidence"] < conf.LOW_CONFIDENCE_BELOW
    assert result["web_only"] is False


def test_a_covered_question_with_a_full_top_5_is_strict() -> None:
    result = _retrieve(_service(chunks([0.82, 0.74, 0.73, 0.72, 0.71, 0.70])))
    assert conf.grounding_level(result["confidence"]) == "strict"


# ---------- the heuristic no longer touches the score (Run A finding 3) ----------

def test_the_keyword_heuristic_asks_for_web_but_leaves_the_score() -> None:
    cosines = [0.82, 0.74, 0.73, 0.72, 0.71]
    matching, unmatched = _retrieve(_service(chunks(cosines, ON_TOPIC))), _retrieve(_service(chunks(cosines, OFF_TOPIC)))
    assert unmatched["confidence"] == pytest.approx(matching["confidence"])
    assert unmatched["fallback_used"] is True  # no query keyword in any chunk → 3 web results
    assert matching["fallback_used"] is False


@pytest.mark.parametrize("cosines", [[0.58], [0.6, 0.5], [0.66, 0.6, 0.55, 0.5, 0.45], [0.7, 0.69, 0.68, 0.67, 0.66]])
def test_with_web_off_no_path_lands_on_a_threshold(cosines: List[float]) -> None:
    for text in (ON_TOPIC, OFF_TOPIC):
        score = _retrieve(_service(chunks(cosines, text)))["confidence"]
        assert score not in (conf.GROUNDING_STRICT_MIN, conf.GROUNDING_LOOSE_MIN)


# ---------- web chunks (Decision 9) ----------

def _web_chunks() -> List[Dict[str, Any]]:
    return [{"text": f"web passage {i}", "metadata": {"url": f"https://en.wikipedia.org/wiki/P{i}"},
             "embedding": FakeEmbedder().embed_texts(["q"])[0]} for i in range(3)]


def _with_web(search: FakeChunkSearch, monkeypatch: pytest.MonkeyPatch, web_chunks: List[Dict[str, Any]]) -> Dict[str, Any]:
    service = _service(search, web=True)
    monkeypatch.setattr(service, "get_web_chunks", lambda *args, **kwargs: [dict(c, metadata=dict(c["metadata"])) for c in web_chunks])
    return _retrieve(service, WORLD_CUP)


def test_web_in_the_top_5_with_weak_documents_grounds_exactly_loose(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _with_web(chunks([0.55, 0.30], OFF_TOPIC), monkeypatch, _web_chunks())
    assert result["web_results"]  # web chunks made the served top 5
    assert result["web_only"] is True
    assert result["confidence"] == conf.WEB_ONLY_CONFIDENCE == conf.GROUNDING_LOOSE_MIN
    assert conf.grounding_level(result["confidence"]) == "loose"
    assert not result["confidence"] < conf.LOW_CONFIDENCE_BELOW  # not a failed query


def test_without_web_chunks_the_documents_score_stands(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _with_web(chunks([0.55, 0.30], OFF_TOPIC), monkeypatch, [])  # web on, Tavily found nothing
    assert result["web_only"] is False
    assert conf.grounding_level(result["confidence"]) == "none"


def test_strong_documents_keep_their_score_next_to_web_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    alone = _retrieve(_service(chunks([0.85, 0.60, 0.40])), WORLD_CUP)
    result = _with_web(chunks([0.85, 0.60, 0.40]), monkeypatch, _web_chunks())
    assert result["web_results"] and result["web_only"] is False
    assert result["confidence"] == pytest.approx(alone["confidence"])
    assert result["confidence"] >= conf.GROUNDING_LOOSE_MIN


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: List[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def test_a_failed_web_search_is_logged_and_recorded_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    # Day 26: the web eval's 6 negatives got no web chunk and nothing said why (a bare `except Exception`).
    service = _service(chunks([0.55, 0.30], OFF_TOPIC), web=True)

    def quota(*args: Any, **kwargs: Any) -> Any:
        raise UsageLimitExceededError("usage limit")

    monkeypatch.setattr(service, "get_web_chunks", quota)
    records, retrieval_logger = _Records(), logging.getLogger("rag_assistant.retrieval")
    retrieval_logger.addHandler(records)  # the app logger may not propagate to pytest's capture
    try:
        result = _retrieve(service, WORLD_CUP)
    finally:
        retrieval_logger.removeHandler(records)

    assert result["web_search"] == {"ran": True, "chunks": 0, "error": "UsageLimitExceededError"}
    assert any("Web search failed (UsageLimitExceededError)" in m for m in records.messages)
    assert result["web_only"] is False and conf.grounding_level(result["confidence"]) == "none"
    assert _retrieve(_service(chunks([0.55]), web=False), WORLD_CUP)["web_search"] == {"ran": False, "chunks": 0, "error": None}


@pytest.mark.parametrize(
    ("score", "level"),
    [(100.0, "strict"), (70.0, "strict"), (69.9, "loose"), (30.0, "loose"), (29.9, "none"), (0.3, "none")],
)
def test_grounding_thresholds(score: float, level: str) -> None:
    assert conf.grounding_level(score) == level


def test_l1_cache_is_per_instance() -> None:
    first, second = _service(chunks([0.9])), _service(chunks([0.9]))
    asked: Any = {"top_k": 5, "rerank_top_k": 5}
    first.l1_cache_store("1", QUERY, 0, DocumentScope.all(), {"results": []}, **asked)

    assert first.l1_cache_lookup("1", QUERY, 0, DocumentScope.all(), **asked) is not None
    assert second.l1_cache_lookup("1", QUERY, 0, DocumentScope.all(), **asked) is None
