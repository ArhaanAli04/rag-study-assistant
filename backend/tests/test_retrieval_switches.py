"""E4 needs retrieval with web search and the L1 cache off, and with chosen fusion weights; the
defaults must stay what production has always run."""
from typing import Any, List

import numpy as np
import pytest

from app.db.scope import DocumentScope
from app.retrieval.concept_map_retriever import ConceptMapRetriever
from app.retrieval.context_assembly import assemble_context
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.embeddings import EmbeddingError
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.retrieval_service import RetrievalService, on_document_scale
from app.services.caches.query_cache import QueryCache
from app.services.caches.web_cache import WebCache
from tests.fakes import FakeChunkSearch, FakeEmbedder, FakeRedis

QUERY = "explain photosynthesis chlorophyll"
ALL = DocumentScope.all()
# What a plain hybrid_retrieve(top_k=5) asks for, as the L1 key records it.
ASKED: Any = {"top_k": 5, "rerank_top_k": 5}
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
    assert (service.vector_weight, service.keyword_weight) == (0.8, 0.2)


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


class AngleEmbedder:
    """The question points along the x axis, so a text's cosine to it is the number the text says."""

    def embed_texts(self, texts: List[str]) -> np.ndarray:
        cosines = [float(t) if t.startswith("0.") else 1.0 for t in texts]
        return np.array([[c, np.sqrt(1 - c * c)] for c in cosines])


def _with_web(cosines: List[float], documents: List[float], monkeypatch: pytest.MonkeyPatch, places: int = 5) -> List[Any]:
    """The served results as (source, score), for web chunks and documents with these cosines."""
    redis_stub = FakeRedis()
    search = FakeChunkSearch(vector=[
        {"score": c, "text": TEXT, "metadata": {"file_name": "notes.pdf", "chunk_index": i}} for i, c in enumerate(documents)
    ])
    service = RetrievalService(
        AngleEmbedder(), search, QueryCache(redis_stub), WebCache(redis_stub),  # type: ignore[arg-type]
    )
    texts = [str(c) for c in cosines]
    monkeypatch.setattr(service, "get_web_chunks", lambda *args, **kwargs: [
        {"text": t, "metadata": {"url": f"https://example.org/{t}"}, "embedding": e}
        for t, e in zip(texts, AngleEmbedder().embed_texts(texts))
    ])
    result = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=20, rerank_top_k=places)
    return [(r["metadata"]["source_type"], round(r["score"], 3)) for r in result["results"]]


@pytest.mark.parametrize(("cosine", "documents", "expected"), [
    (0.7, [0.8, 0.6], 0.5),  # halfway between the documents' worst and best
    (0.9, [0.8, 0.6], 1.0),  # better than every document: equal to the best, not above it
    (0.5, [0.8, 0.6], 0.0),
    (0.7, [], 0.7),
    (-0.1, [], 0.0),
    (0.7, [0.7], 1.0),  # one document, or several with one cosine: no range to scale with
    (0.6, [0.7], 0.0),
])
def test_a_web_cosine_on_the_documents_scale(cosine: float, documents: List[float], expected: float) -> None:
    assert on_document_scale(cosine, documents) == pytest.approx(expected)


def test_a_web_chunk_is_ranked_among_the_documents_by_its_own_cosine(monkeypatch: pytest.MonkeyPatch) -> None:
    served = _with_web([0.65, 0.95], [0.8, 0.7, 0.6], monkeypatch)

    # Documents: 0.8 x (1, 0.5, 0). The web page with 0.95 ties with the best document and comes after it.
    assert served == [("local", 0.8), ("web", 0.8), ("local", 0.4), ("web", 0.2), ("local", 0.0)]


def test_web_pages_take_two_of_five_places_when_the_documents_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    documents = [0.85, 0.75, 0.74, 0.73, 0.72, 0.71]

    served = _with_web([0.9] * 4, documents, monkeypatch)
    assert [source for source, _ in served] == ["local", "web", "web", "local", "local"]
    map_sized = _with_web([0.9] * 10, documents, monkeypatch, places=15)  # a concept map asks for 15
    assert sum(source == "web" for source, _ in map_sized) == 6


def test_a_chat_without_documents_may_be_all_web(monkeypatch: pytest.MonkeyPatch) -> None:
    assert [source for source, _ in _with_web([0.9] * 6, [], monkeypatch)] == ["web"] * 5


def test_a_web_only_concept_map_keeps_every_web_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(counting_search())
    pages = [{"text": f"p{i}", "metadata": {"url": f"https://example.org/{i}", "title": "t"}, "embedding": None} for i in range(9)]
    monkeypatch.setattr(service, "get_web_chunks", lambda *args, **kwargs: pages)

    result = ConceptMapRetriever(service).retrieve_for_concept_map(
        topic="photosynthesis", user_id="1", doc_version=0, scope=ALL, use_documents=False, use_web=True, max_results=5,
    )

    assert len(result["web_results"]) == 9


def test_weak_documents_leave_every_place_open_to_the_web(monkeypatch: pytest.MonkeyPatch) -> None:
    served = _with_web([0.9] * 4, [0.55, 0.50, 0.45, 0.40, 0.35], monkeypatch)

    assert [source for source, _ in served] == ["local", "web", "web", "web", "web"]


def test_web_pages_come_last_when_the_question_could_not_be_embedded(monkeypatch: pytest.MonkeyPatch) -> None:
    redis_stub = FakeRedis()
    hits = [{"score": s, "text": TEXT, "metadata": {"file_name": "n.pdf", "chunk_index": i}} for i, s in enumerate((2.0, 1.0))]
    service = RetrievalService(
        FailingEmbedder(), FakeChunkSearch(keyword=hits), QueryCache(redis_stub), WebCache(redis_stub),  # type: ignore[arg-type]
    )
    page = {"text": "web", "metadata": {"url": "https://example.org"}, "embedding": np.array([1.0, 0.0])}
    monkeypatch.setattr(service, "get_web_chunks", lambda *args, **kwargs: [page])

    result = service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=5)

    assert [r["metadata"]["source_type"] for r in result["results"]] == ["local", "local", "web"]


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


def deep_search(count: int = 20) -> FakeChunkSearch:
    return FakeChunkSearch(vector=[
        {"score": 0.9 - i * 0.01, "text": f"photosynthesis passage {i}", "metadata": {"file_name": "notes.pdf", "chunk_index": i}}
        for i in range(count)
    ])


def _retrieve(service: RetrievalService, top_k: int = 20, **kwargs: Any) -> Any:
    return service.hybrid_retrieve(QUERY, user_id="1", doc_version=0, scope=ALL, top_k=top_k, **kwargs)


def test_a_map_and_a_chat_with_the_same_words_do_not_share_an_l1_entry() -> None:
    # A project concept map (15 results) and a project chat (5) on "LSTM" shared one entry until Day 28.
    service = _service(deep_search(), web_search_enabled=False)

    assert len(_retrieve(service, top_k=15, rerank_top_k=15)["results"]) == 15
    chat = _retrieve(service, top_k=5)

    assert "from_l1_cache" not in chat
    assert len(chat["results"]) == 5
    assert _retrieve(service, top_k=5)["from_l1_cache"] is True


def test_a_weak_match_deep_in_the_pool_does_not_stop_the_extra_web_search(monkeypatch: pytest.MonkeyPatch) -> None:
    search = deep_search()
    for i, chunk in enumerate(search.vector):
        chunk["text"] = "photosynthesis" if i == 15 else "unrelated words"
    service = _service(search)
    requested: List[int] = []
    monkeypatch.setattr(service, "get_web_chunks", lambda query, max_results: requested.append(max_results) or [])

    _retrieve(service)

    assert requested == [3]
