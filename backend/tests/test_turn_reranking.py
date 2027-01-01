"""R1 (Day 28): a chat turn is reranked once, over its sub-queries' merged candidates."""
import logging
import time
from typing import Any, Dict, List, Optional, Sequence

import httpx
import pytest
from google.genai import errors as genai_errors

from app.db.scope import DocumentScope
from app.generation import passage_reranker
from app.generation.passage_reranker import GeminiPassageReranker
from app.retrieval import confidence as conf
from app.retrieval.context_assembly import CHAT_TOP_K, RERANK_TOP_K, AssembledContext, assemble_context
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.pg_chunk_search import Candidates
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.reranker import RerankError, merge_pools
from app.retrieval.retrieval_service import RetrievalService
from app.services.caches.query_cache import QueryCache
from app.services.caches.web_cache import WebCache
from tests.fakes import FakeEmbedder, FakeRedis
from tests.test_passage_reranker import ScriptedClient

WHOLE = "What is photosynthesis?"
SPLIT = "What is photosynthesis and what is chlorophyll?"


class ScriptedReranker:
    """Returns ``ranking`` (positions, best first) or raises it."""

    def __init__(self, ranking: Any) -> None:
        self.ranking = ranking
        self.asked: List[str] = []
        self.passages: List[List[str]] = []

    def rank(self, query: str, passages: Sequence[str], usage: Optional[Any] = None) -> List[int]:
        self.asked.append(query)
        self.passages.append(list(passages))
        if isinstance(self.ranking, Exception):
            raise self.ranking
        return list(self.ranking)


class SearchPerQuery:
    """Every new keyword query finds the next of ``pools`` (chunk ids, best first)."""

    def __init__(self, *pools: Sequence[int]) -> None:
        self.pools = list(pools)
        self.by_query: Dict[str, Sequence[int]] = {}

    def search(self, embedding: Any, keyword_query: str, user_id: str, top_k: int, scope: DocumentScope) -> Any:
        if keyword_query not in self.by_query:
            self.by_query[keyword_query] = self.pools.pop(0)
        return Candidates(vector=[
            {"score": 0.9 - i * 0.01, "text": f"passage {n}", "metadata": {"id": n, "file_name": "notes.pdf", "page_num": n}}
            for i, n in enumerate(self.by_query[keyword_query][:top_k])
        ], keyword=[])


def _service(*pools: Sequence[int], reranker: Any = None, web: bool = False) -> RetrievalService:
    redis_stub = FakeRedis()
    return RetrievalService(
        embedding_service=FakeEmbedder(), chunk_search=SearchPerQuery(*pools),  # type: ignore[arg-type]
        query_cache=QueryCache(redis_stub), web_cache=WebCache(redis_stub),  # type: ignore[arg-type]
        web_search_enabled=web, reranker=reranker,
    )


def _turn(service: RetrievalService, question: str, top_k: int = 20) -> AssembledContext:
    return assemble_context(
        service, QueryDecomposer(), SimpleContextCompressor(),
        query=question, user_id="1", doc_version=0, scope=DocumentScope.all(), top_k=top_k,
    )


def _ids(chunks: Sequence[Dict[str, Any]]) -> List[Any]:
    return [c["metadata"]["id"] for c in chunks]


def _pool(*scored: Any) -> List[Dict[str, Any]]:
    return [{"text": f"passage {n}", "score": score, "metadata": {"id": n}} for n, score in scored]


# --- the merged pool ---------------------------------------------------------------------------------
def test_the_cap_takes_from_every_sub_query_in_turn() -> None:
    strong = _pool(*((n, 1.0 - n / 100) for n in range(20)))
    weak = _pool(*((n, 0.3 - n / 1000) for n in range(100, 120)))
    other = _pool(*((n, 0.2 - n / 10000) for n in range(200, 220)))

    merged = merge_pools([strong, weak, other], cap=20)

    assert sorted(_ids(merged)) == [*range(7), *range(100, 107), *range(200, 206)]
    assert [c["score"] for c in merged] == sorted((c["score"] for c in merged), reverse=True)


def test_a_chunk_two_sub_queries_found_counts_once_with_its_best_score() -> None:
    merged = merge_pools([_pool((1, 0.9), (2, 0.4)), _pool((2, 0.8), (1, 0.7), (3, 0.1))], cap=20)

    assert [(c["metadata"]["id"], c["score"]) for c in merged] == [(1, 0.9), (2, 0.8), (3, 0.1)]


def test_a_short_pool_leaves_its_places_to_the_others() -> None:
    merged = merge_pools([_pool((1, 0.9)), _pool(*((n, 0.5) for n in range(10, 30)))], cap=5)

    assert sorted(_ids(merged)) == [1, 10, 11, 12, 13]


def test_web_chunks_without_an_id_are_told_apart_and_the_pools_stay_untouched() -> None:
    page = [
        {"text": t, "score": 0.5, "metadata": {"url": "https://example.org", "offset_start": start}}
        for t, start in (("one", 0), ("two", 900))
    ]
    merged = merge_pools([page, page], cap=20)

    assert [c["text"] for c in merged] == ["one", "two"]
    assert all("rerank_score" not in c for c in page)  # they may be the L1 cache's own


# --- the turn ----------------------------------------------------------------------------------------
def test_a_split_question_makes_one_call_with_the_whole_question() -> None:
    reranker = ScriptedReranker([19, 0])
    service = _service(range(0, 20), range(100, 120), reranker=reranker)
    assert len(QueryDecomposer().decompose(SPLIT)) == 2

    context = _turn(service, SPLIT)

    assert reranker.asked == [SPLIT]
    assert len(reranker.passages[0]) == 20
    assert context.ranking is not None and context.ranking.model_ranked
    assert sorted(_ids(context.ranking.pool)) == [*range(10), *range(100, 110)]
    asked = reranker.passages[0]
    assert [c["text"] for c in context.ranking.served] == [asked[i] for i in (19, 0, 1, 2, 3)]
    assert context.chunks[0]["text"] == asked[19]


def test_an_unsplit_question_is_ranked_over_its_own_pool_in_fusion_order() -> None:
    reranker = ScriptedReranker([17, 3])

    context = _turn(_service(range(20), reranker=reranker), WHOLE)

    assert reranker.asked == [WHOLE]
    assert reranker.passages == [[f"passage {n}" for n in range(20)]]
    assert context.ranking is not None and len(context.ranking.pool) == 20
    assert _ids(context.ranking.served) == [17, 3, 0, 1, 2]  # what the model left out follows
    assert [c["rerank_score"] for c in context.ranking.served] == [1 / n for n in range(1, 6)]


@pytest.mark.parametrize("question", [WHOLE, SPLIT])
def test_without_a_reranker_each_sub_query_serves_the_five_of_its_own_pool(
    question: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The chat as adopted on Day 28: what hybrid_retrieve alone serves, never the merged pool.
    service = _service(range(0, 20), range(100, 120))
    served: List[Any] = []

    def spy(top_results: Any, all_results: Any, max_parents: int) -> List[Dict[str, Any]]:
        served.append((_ids(top_results), len(all_results)))
        return []

    monkeypatch.setattr(service, "expand_to_parent_context", spy)
    context = _turn(service, question, top_k=CHAT_TOP_K)

    assert context.ranking is None
    assert served == [([*range(RERANK_TOP_K)], 20), ([*range(100, 100 + RERANK_TOP_K)], 20)][: len(context.sub_queries)]


@pytest.mark.parametrize("reply,late,failure", [
    ('{"ranking": [9]}', True, "timeout"),
    (httpx.ReadTimeout("slow"), False, "timeout"),
    (genai_errors.ServerError(503, {"error": {"message": "overloaded"}}), False, "Gemini 503"),
    ("not json", False, "unreadable ranking"),
])
def test_a_failed_call_serves_the_merged_pool_in_fusion_order(
    reply: Any, late: bool, failure: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(logging.getLogger("rag_assistant"), "propagate", True)
    client = ScriptedClient(reply)
    reranker = GeminiPassageReranker(client, "fake-model")  # type: ignore[arg-type]
    if late:
        monkeypatch.setattr(passage_reranker, "DEADLINE_SECONDS", 0.1)
        answer = client.generate_content
        monkeypatch.setattr(client, "generate_content", lambda **request: time.sleep(0.4) or answer(**request))

    context = _turn(_service(range(0, 20), range(100, 120), reranker=reranker), SPLIT)

    assert len(client.requests) == (0 if late else 1)  # no retry; a late call hasn't answered yet
    assert context.ranking is not None
    assert (context.ranking.model_ranked, context.ranking.failure) == (False, failure)
    scores = [c["score"] for c in context.ranking.pool]
    assert scores == sorted(scores, reverse=True)
    assert set(_ids(context.ranking.served)) & set(range(20)) and set(_ids(context.ranking.served)) & set(range(100, 120))
    assert f"Reranking failed ({failure})" in caplog.text


def test_a_failed_ranking_is_tried_again_on_the_next_turn() -> None:
    # The pools come from the L1 cache then; the ranking never does.
    reranker = ScriptedReranker(RerankError("timeout"))
    service = _service(range(20), reranker=reranker)

    _turn(service, WHOLE)
    reranker.ranking = [17]
    context = _turn(service, WHOLE)

    assert len(reranker.asked) == 2
    assert context.ranking is not None and _ids(context.ranking.served)[0] == 17


def test_no_call_when_there_is_nothing_to_choose() -> None:
    reranker = ScriptedReranker([4])
    context = _turn(_service(range(5), reranker=reranker), WHOLE)

    assert reranker.asked == []
    assert context.ranking is not None and _ids(context.ranking.served) == [0, 1, 2, 3, 4]


@pytest.mark.parametrize("question", [WHOLE, SPLIT])
def test_reranking_leaves_the_confidence_alone(question: str) -> None:
    # It measures the search scores, so the order the model picks must not move it.
    plain = _turn(_service(range(20), range(100, 120)), question)
    reranked = _turn(_service(range(20), range(100, 120), reranker=ScriptedReranker([17])), question)

    assert reranked.confidence == pytest.approx(plain.confidence)


@pytest.mark.parametrize("web_first", [True, False])
def test_a_web_page_lifts_a_weak_turn_to_loose_only_when_the_model_picks_it(
    web_first: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(conf, "score_from_signals", lambda signals: 12.0)
    reranker = ScriptedReranker([])
    service = _service(range(20), reranker=reranker, web=True)
    page = {"text": "a web page", "metadata": {"url": "https://example.org", "offset_start": 0},
            "embedding": FakeEmbedder().embed_texts(["q"])[0]}
    monkeypatch.setattr(service, "get_web_chunks", lambda *args, **kwargs: [page])
    pool = [c["text"] for c in merge_pools([service.hybrid_retrieve(
        WHOLE, user_id="1", doc_version=0, scope=DocumentScope.all(), top_k=20)["all_candidates"]], cap=20)]
    position = pool.index("a web page")
    reranker.ranking = [position] if web_first else [i for i in range(6) if i != position]

    context = _turn(service, WHOLE)

    assert len(reranker.passages[0]) == 21  # ranked together with the documents
    assert context.confidence == (conf.WEB_ONLY_CONFIDENCE if web_first else 12.0)
