"""E4 needs retrieval with web search and the L1 cache off, and with chosen fusion weights; the
defaults must stay what production has always run."""
import logging
from typing import Any, List, Optional, Sequence

import pytest

from app.db.scope import DocumentScope
from app.retrieval.context_assembly import assemble_context
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.embeddings import EmbeddingError
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.reranker import TURN_RERANK_SECONDS, RerankBudget, RerankError
from app.retrieval.retrieval_service import RetrievalService
from app.services.caches.query_cache import QueryCache
from app.services.caches.web_cache import WebCache
from tests.fakes import FakeChunkSearch, FakeEmbedder, FakeRedis

QUERY = "explain photosynthesis chlorophyll"
ALL = DocumentScope.all()
# What a plain hybrid_retrieve(top_k=5) asks for, as the L1 key records it.
ASKED: Any = {"top_k": 5, "rerank_top_k": 5, "reranked": False}
TEXT = "Photosynthesis uses chlorophyll to turn light into chemical energy."


def counting_search() -> FakeChunkSearch:
    return FakeChunkSearch(vector=[
        {"score": 0.9 - i * 0.1, "text": TEXT, "metadata": {"file_name": "notes.pdf", "chunk_index": i}}
        for i in range(3)
    ])


def _service(chunk_search: FakeChunkSearch, **switches: Any) -> RetrievalService:
    redis_stub = FakeRedis()
    return RetrievalService(
        embedding_service=FakeEmbedder(),
        chunk_search=chunk_search,
        query_cache=QueryCache(redis_stub),  # type: ignore[arg-type]
        web_cache=WebCache(redis_stub),  # type: ignore[arg-type]
        **switches,
    )


def test_defaults_are_production_behaviour() -> None:
    service = _service(counting_search())

    assert service.web_search_enabled is True
    assert service.l1_cache_enabled is True
    assert (service.vector_weight, service.keyword_weight) == (0.6, 0.4)


def test_web_search_off_never_calls_the_web(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(counting_search(), web_search_enabled=False)

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("web search was called")

    monkeypatch.setattr(service, "get_web_chunks", fail)
    result = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    assert result["web_results"] == []
    assert all(r["metadata"]["source_type"] == "local" for r in result["results"])


def test_include_web_false_skips_the_web_for_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    # Day 17: a documents-only concept map paid for a Tavily search and its embeddings, then dropped them.
    service = _service(counting_search())  # web search on, as in production
    calls: list = []
    monkeypatch.setattr(service, "get_web_chunks", lambda *args, **kwargs: calls.append(args) or [])

    service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5, include_web=False)
    assert calls == []
    service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)
    assert len(calls) == 1


def test_include_web_is_part_of_the_l1_key() -> None:
    chunk_search = counting_search()
    service = _service(chunk_search, web_search_enabled=False)

    service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)
    documents_only = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5, include_web=False)

    assert "from_l1_cache" not in documents_only  # a with-web result is never replayed as documents-only
    assert chunk_search.searches == 2
    assert service.l1_cache_lookup("1", QUERY, 0, ALL, include_web=False, **ASKED) is not None


def test_l1_cache_off_recomputes_a_repeated_query() -> None:
    chunk_search = counting_search()
    service = _service(chunk_search, web_search_enabled=False, l1_cache_enabled=False)

    first = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)
    second = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    assert chunk_search.searches == 2
    assert "from_l1_cache" not in second
    assert service.l1_cache_lookup("1", QUERY, 0, ALL, **ASKED) is None
    assert first["results"] == second["results"]


def test_l1_cache_on_replays_a_repeated_query() -> None:
    chunk_search = counting_search()
    service = _service(chunk_search, web_search_enabled=False)

    service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)
    second = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    assert chunk_search.searches == 1
    assert second["from_l1_cache"] is True


def test_one_search_call_per_retrieval_returns_both_halves() -> None:
    # CO6: vector and keyword candidates come from one ChunkSearch.search, i.e. one DB session.
    keyword_only = {"score": 2.0, "text": TEXT, "metadata": {"file_name": "notes.pdf", "chunk_index": 9}}
    chunk_search = FakeChunkSearch(vector=counting_search().vector, keyword=[keyword_only])
    service = _service(chunk_search, web_search_enabled=False, l1_cache_enabled=False)

    result = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    assert chunk_search.searches == 1
    assert 9 in {c["metadata"]["chunk_index"] for c in result["all_candidates"]}


class FailingEmbedder:
    def embed_texts(self, texts: Any) -> Any:
        raise EmbeddingError("embedding text 1 of 1 failed: ClientError")


class RecordingChunkSearch(FakeChunkSearch):
    def __init__(self, **lists: Any) -> None:
        super().__init__(**lists)
        self.embeddings: list = []

    def search(self, query_embedding: Any, keyword_query: str, user_id: str, top_k: int, scope: Any) -> Any:
        self.embeddings.append(query_embedding)
        return super().search(query_embedding, keyword_query, user_id, top_k, scope)


def test_a_failed_query_embedding_degrades_to_keyword_only_and_is_not_cached() -> None:
    keyword_hit = {"score": 2.0, "text": TEXT, "metadata": {"file_name": "notes.pdf", "chunk_index": 7}}
    chunk_search = RecordingChunkSearch(vector=counting_search().vector, keyword=[keyword_hit])
    redis_stub = FakeRedis()
    service = RetrievalService(
        FailingEmbedder(), chunk_search, QueryCache(redis_stub), WebCache(redis_stub),  # type: ignore[arg-type]
        web_search_enabled=False,
    )

    result = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    assert chunk_search.embeddings == [None]  # the vector half is skipped, not searched with zeros
    assert [r["metadata"]["chunk_index"] for r in result["results"]] == [7]
    assert service.l1_cache_lookup("1", QUERY, 0, ALL, **ASKED) is None


def test_fusion_weights_are_applied() -> None:
    # Only the vector half has results, so the best hybrid score is exactly the vector weight.
    service = _service(counting_search(), web_search_enabled=False, vector_weight=1.0, keyword_weight=0.0)

    result = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    assert result["results"][0]["score"] == pytest.approx(1.0)


def test_assemble_context_matches_the_retrieval_result() -> None:
    service = _service(counting_search(), web_search_enabled=False, l1_cache_enabled=False)
    direct = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    context = assemble_context(
        service, QueryDecomposer(), SimpleContextCompressor(),
        query=QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5,
    )

    assert context.sub_queries == [QUERY]
    assert context.confidence == pytest.approx(direct["confidence"])
    # Below WEB_FALLBACK_BELOW the flag is set even with web search off; it records the decision.
    assert context.fallback_used is direct["fallback_used"]
    assert 0 < len(context.chunks) <= SimpleContextCompressor().max_chunks
    assert all(len(c["text"]) <= SimpleContextCompressor().max_chars_per_chunk for c in context.chunks)


# --- reranking (R1, Day 28) ------------------------------------------------------------------------
class ScriptedReranker:
    """Returns ``ranking`` (positions, best first) or raises it."""

    def __init__(self, ranking: Any) -> None:
        self.ranking = ranking
        self.passages: List[List[str]] = []
        self.budgets: List[RerankBudget] = []

    def rank(self, query: str, passages: Sequence[str], budget: RerankBudget, usage: Optional[Any] = None) -> List[int]:
        self.passages.append(list(passages))
        self.budgets.append(budget)
        if isinstance(self.ranking, Exception):
            raise self.ranking
        return list(self.ranking)


def deep_search(count: int = 20) -> FakeChunkSearch:
    return FakeChunkSearch(vector=[
        {"score": 0.9 - i * 0.01, "text": f"photosynthesis passage {i}", "metadata": {"file_name": "notes.pdf", "chunk_index": i}}
        for i in range(count)
    ])


def _served(result: Any) -> List[int]:
    return [r["metadata"]["chunk_index"] for r in result["results"]]


def _retrieve(service: RetrievalService, top_k: int = 20, **kwargs: Any) -> Any:
    return service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=top_k, **kwargs)


def test_the_reranker_sees_the_whole_pool_and_picks_the_served_five() -> None:
    reranker = ScriptedReranker([17, 3])
    service = _service(deep_search(), web_search_enabled=False, reranker=reranker)

    result = _retrieve(service)

    assert reranker.passages == [[f"photosynthesis passage {i}" for i in range(20)]]  # in fusion order
    assert _served(result) == [17, 3, 0, 1, 2]  # what the model left out follows in fusion order
    assert [r["rerank_score"] for r in result["results"]] == [1 / n for n in range(1, 6)]
    assert result["rerank"] == {"model_ranked": True, "failure": None}
    assert len(result["all_candidates"]) == 20


def test_reranking_leaves_confidence_alone() -> None:
    plain = _retrieve(_service(deep_search(), web_search_enabled=False), top_k=5)
    reranked = _retrieve(_service(deep_search(), web_search_enabled=False, reranker=ScriptedReranker([17])))

    # The signals come from the raw search scores, and the margin is best minus 5th best at any depth.
    assert reranked["confidence"] == pytest.approx(plain["confidence"])


def test_a_failed_ranking_serves_the_fusion_order_and_is_not_cached(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(logging.getLogger("rag_assistant"), "propagate", True)
    reranker = ScriptedReranker(RerankError("timeout"))
    service = _service(deep_search(), web_search_enabled=False, reranker=reranker)

    result = _retrieve(service)

    assert _served(result) == [0, 1, 2, 3, 4]
    assert result["rerank"] == {"model_ranked": False, "failure": "timeout"}
    assert "Reranking failed (timeout)" in caplog.text
    _retrieve(service)
    assert len(reranker.passages) == 2  # the next turn tries again instead of replaying the fallback


def test_no_call_when_there_is_nothing_to_choose() -> None:
    reranker = ScriptedReranker([4])
    result = _retrieve(_service(deep_search(5), web_search_enabled=False, reranker=reranker))

    assert reranker.passages == []
    assert _served(result) == [0, 1, 2, 3, 4]


def test_rerank_false_keeps_the_fusion_order() -> None:
    reranker = ScriptedReranker([17])
    result = _retrieve(_service(deep_search(), web_search_enabled=False, reranker=reranker), rerank=False)

    assert reranker.passages == []
    assert _served(result) == [0, 1, 2, 3, 4]


def test_all_sub_queries_of_a_turn_share_one_budget_and_each_turn_gets_its_own() -> None:
    reranker = ScriptedReranker([1])
    service = _service(deep_search(), web_search_enabled=False, l1_cache_enabled=False, reranker=reranker)
    question = "What is photosynthesis and what is chlorophyll?"
    parts = len(QueryDecomposer().decompose(question))
    assert parts > 1

    for _ in range(2):
        assemble_context(
            service, QueryDecomposer(), SimpleContextCompressor(),
            query=question, user_id="1", doc_version=0, scope=ALL, top_k=20,
        )

    first, second = reranker.budgets[:parts], reranker.budgets[parts:]
    assert len({id(b) for b in first}) == len({id(b) for b in second}) == 1
    assert first[0] is not second[0]
    assert first[0].remaining == TURN_RERANK_SECONDS


def test_a_map_and_a_chat_with_the_same_words_do_not_share_an_l1_entry() -> None:
    # A project concept map (15 results) and a project chat (5) on "LSTM" shared one entry until Day 28.
    service = _service(deep_search(), web_search_enabled=False)

    assert len(_retrieve(service, top_k=15, rerank_top_k=15)["results"]) == 15
    chat = _retrieve(service, top_k=5)

    assert "from_l1_cache" not in chat
    assert len(chat["results"]) == 5
    assert _retrieve(service, top_k=5)["from_l1_cache"] is True


def test_reranked_and_plain_results_do_not_share_an_l1_entry() -> None:
    service = _service(deep_search(), web_search_enabled=False, reranker=ScriptedReranker([17]))

    assert _served(_retrieve(service))[0] == 17
    plain = _retrieve(service, rerank=False)

    assert "from_l1_cache" not in plain
    assert _served(plain)[0] == 0


def test_the_model_ranks_web_pages_together_with_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    class PrefersWeb(ScriptedReranker):
        def rank(
            self, query: str, passages: Sequence[str], budget: RerankBudget, usage: Optional[Any] = None
        ) -> List[int]:
            super().rank(query, passages, budget, usage)
            return [list(passages).index("a web page")]

    reranker = PrefersWeb([])
    service = _service(deep_search(), reranker=reranker)
    web = {"text": "a web page", "metadata": {"url": "https://example.org"}}
    monkeypatch.setattr(service, "get_web_chunks", lambda *args, **kwargs: [web])

    result = _retrieve(service)

    assert len(reranker.passages[0]) == 21
    assert result["results"][0]["metadata"]["source_type"] == "web"


def test_a_weak_match_deep_in_the_pool_does_not_stop_the_extra_web_search(monkeypatch: pytest.MonkeyPatch) -> None:
    search = deep_search()
    for i, chunk in enumerate(search.vector):
        chunk["text"] = "photosynthesis" if i == 15 else "unrelated words"
    service = _service(search)
    requested: List[int] = []
    monkeypatch.setattr(service, "get_web_chunks", lambda query, max_results: requested.append(max_results) or [])

    _retrieve(service)

    assert requested == [3]
