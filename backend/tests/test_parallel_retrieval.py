"""CO2 (Day 29): the parts of a question are searched at the same time, and the topic tag runs beside the answer."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Callable, Dict, Iterator, List

import numpy as np
import pytest

from app.core.request_id import RequestContext, current_request_id, request_context_var
from app.db.models import Session as ChatSession
from app.db.repositories import users as users_repo
from app.db.scope import DocumentScope
from app.db.session import POSTGRES_POOL_SIZE, SessionLocal, engine
from app.retrieval import context_assembly
from app.retrieval.context_assembly import MAX_PARALLEL_SEARCHES, AssembledContext, assemble_context
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.embeddings import EMBEDDING_DIM
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.retrieval_service import L1_CACHE_MAX_ENTRIES, RetrievalService
from app.services import chat_pipeline
from app.services.caches.query_cache import QueryCache
from app.services.caches.web_cache import WebCache
from tests.conftest import Account
from tests.fakes import FakeChunkSearch, FakeEmbedder, FakeRedis
from tests.test_api_smoke import QUESTION, assert_contract, chat, upload

FIVE_PARTS = "alpha? beta? gamma? delta? epsilon?"


class FakeRetrieval:
    """hybrid_retrieve as a function of the sub-query; no expansion."""

    reranker = None

    def __init__(self, search: Callable[[str], None]) -> None:
        self.search = search

    def hybrid_retrieve(self, query: str, **kwargs: Any) -> Dict[str, Any]:
        self.search(query)
        chunk = {"text": query, "metadata": {"id": query}, "score": 0.5, "rerank_score": 0.5}
        return {"results": [chunk], "all_candidates": [chunk], "confidence": 50.0, "fallback_used": False,
                "signals": {"best_cosine": float(len(query))}}

    def expand_to_parent_context(self, **kwargs: Any) -> List[Dict[str, Any]]:
        return []


def _assemble(search: Callable[[str], None], question: str = FIVE_PARTS) -> AssembledContext:
    return assemble_context(
        FakeRetrieval(search), QueryDecomposer(), SimpleContextCompressor(),  # type: ignore[arg-type]
        query=question, user_id="1", doc_version=0, top_k=20, scope=DocumentScope.all(),
    )


def test_results_keep_the_questions_order_when_the_first_part_is_slowest() -> None:
    context = _assemble(lambda part: time.sleep(0.3 if part == "alpha?" else 0))

    assert [c["text"] for c in context.chunks] == ["alpha?", "beta?", "gamma?", "delta?", "epsilon?"]
    assert [s["best_cosine"] for s in context.signals] == [float(len(p)) for p in context.sub_queries]


def test_three_parts_are_searched_at_once_and_never_more() -> None:
    lock, together = threading.Lock(), threading.Barrier(MAX_PARALLEL_SEARCHES, timeout=5)
    running, peak, order = 0, 0, 0

    def search(part: str) -> None:
        nonlocal running, peak, order
        with lock:
            running, order = running + 1, order + 1
            peak, first_batch = max(peak, running), order <= MAX_PARALLEL_SEARCHES
        if first_batch:
            together.wait()  # breaks, and fails the test, unless all three are in here together
        time.sleep(0.05)
        with lock:
            running -= 1

    _assemble(search)

    assert peak == MAX_PARALLEL_SEARCHES == 3


def test_one_failing_part_fails_the_turn() -> None:
    def search(part: str) -> None:
        if part == "gamma?":
            raise ConnectionError("database gone")

    with pytest.raises(ConnectionError, match="database gone"):
        _assemble(search)


def test_every_part_logs_under_the_requests_id() -> None:
    seen: List[str] = []
    token = request_context_var.set(RequestContext(request_id="req-29"))
    try:
        _assemble(lambda part: seen.append(current_request_id()))
    finally:
        request_context_var.reset(token)

    assert seen == ["req-29"] * 5


def test_a_question_in_one_part_starts_no_thread() -> None:
    threads: List[str] = []

    _assemble(lambda part: threads.append(threading.current_thread().name), "What is an LSTM?")

    assert threads == [threading.current_thread().name]


def test_the_l1_cache_survives_stores_and_purges_from_several_threads() -> None:
    redis_stub = FakeRedis()
    service = RetrievalService(FakeEmbedder(), FakeChunkSearch(), QueryCache(redis_stub), WebCache(redis_stub))  # type: ignore[arg-type]
    errors: List[BaseException] = []

    def work(user: str) -> None:
        try:
            for i in range(400):
                service.l1_cache_store(user, f"q{i}", 0, DocumentScope.all(), {}, top_k=20, rerank_top_k=5)
                service.l1_cache_purge_user("0")
        except (RuntimeError, KeyError) as exc:
            errors.append(exc)

    workers = [threading.Thread(target=work, args=(str(n),)) for n in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert errors == []
    assert len(service._l1_cache) <= L1_CACHE_MAX_ENTRIES


# --- a busy connection pool -------------------------------------------------------------------------

@pytest.fixture
def small_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's pool without its overflow: it waits in the same way, but at 5 connections. A full pool of 10 is all that
    the local rag_app role may open, and a running dev backend already holds some of them. The wait ends after 5 s
    instead of 30, so a turn that waits for itself fails quickly."""
    monkeypatch.setattr(engine.pool, "_max_overflow", 0)
    monkeypatch.setattr(engine.pool, "_timeout", 5)


def test_a_three_part_turn_finishes_on_one_free_connection(client: Any, account: Account, small_pool: None) -> None:
    # A turn that kept a connection while waiting for another would never finish here.
    upload(client, account)
    busy = [engine.connect() for _ in range(POSTGRES_POOL_SIZE - 1)]
    try:
        result = assert_contract(chat(client, account, "What is chunking? How are files stored? What does retrieval do?"))
        assert engine.pool.checkedout() == len(busy)
    finally:
        for connection in busy:
            connection.close()

    assert result["metadata"]["sources"]


def test_searches_wait_for_a_connection_when_the_pool_is_empty(client: Any, account: Account, small_pool: None) -> None:
    upload(client, account)
    user_id = str(client.get("/me", headers=account.headers).json()["id"])
    search = client.app.state.services.retrieval_service.chunk_search
    question = np.eye(1, EMBEDDING_DIM, dtype=np.float32)[0]
    busy = [engine.connect() for _ in range(POSTGRES_POOL_SIZE)]
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_SEARCHES) as executor:
        try:
            searches = [
                executor.submit(search.search, question, "documents", user_id, 5, DocumentScope.all())
                for _ in range(MAX_PARALLEL_SEARCHES)
            ]
            assert not wait(searches, timeout=0.5).done
        finally:
            for connection in busy:
                connection.close()
        assert all(found.result(timeout=10).vector for found in searches)


# --- the topic tag beside the answer ---------------------------------------------------------------

class HangingTagger:
    """The topic call hangs until the test lets it answer."""

    def __init__(self, client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self.answer, self.answered = threading.Event(), threading.Event()
        monkeypatch.setattr(client.app.state.services.chat_pipeline.topic_classifier, "classify_topic", self._classify)

    def _classify(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        self.answer.wait(8)
        self.answered.set()
        return {"topic": "Deep Learning", "confidence": 0.85}


@pytest.fixture
def tagger(client: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[HangingTagger]:
    hanging = HangingTagger(client, monkeypatch)
    yield hanging
    hanging.answer.set()


def _topic(session_id: int) -> str:
    with SessionLocal() as db:
        return db.get(ChatSession, session_id).topic


def _events(client: Any, account: Account) -> Iterator[str]:
    """The turn's frames one by one, as Starlette asks for them."""
    with SessionLocal() as db:
        user = users_repo.get_by_email(db, account.email)
        yield from client.app.state.services.chat_pipeline.answer(db, user, QUESTION, session_id=0, mode="quick").events


@pytest.mark.parametrize("replayed", [False, True])
def test_done_is_sent_while_tagging_hangs_and_the_late_tag_is_still_saved(
    client: Any, account: Account, tagger: HangingTagger, replayed: bool,
) -> None:
    upload(client, account)
    if replayed:
        tagger.answer.set()
        assert_contract(chat(client, account))  # fills the semantic cache
        tagger.answer.clear()
        tagger.answered.clear()

    frames = _events(client, account)
    received: List[str] = []
    for frame in frames:
        received.append(frame)
        if "[DONE]" in frame:
            break
    session_id = json.loads(received[0][len("data: "):])["data"]["session_id"]

    assert not tagger.answered.is_set()  # nothing waited for the tag
    assert json.loads(received[-2][len("data: "):])["type"] == "message_id"
    assert _topic(session_id) == "General"

    tagger.answer.set()
    assert list(frames) == []  # no frame after [DONE]
    assert _topic(session_id) == "Deep Learning"


def test_a_tag_that_never_comes_leaves_the_turn_complete_and_the_topic_open(
    client: Any, account: Account, tagger: HangingTagger, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(chat_pipeline, "TOPIC_TIMEOUT_SECONDS", 0.05)

    result = assert_contract(chat(client, account))

    assert _topic(result["metadata"]["session_id"]) == "General"


def test_a_crash_while_tagging_costs_only_the_tag(
    client: Any, account: Account, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def crash(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("prompt registry broke")

    monkeypatch.setattr(client.app.state.services.chat_pipeline.topic_classifier, "prompt", crash)

    result = assert_contract(chat(client, account))

    assert _topic(result["metadata"]["session_id"]) == "General"


def test_the_sequential_limit_gives_the_same_context(monkeypatch: pytest.MonkeyPatch) -> None:
    # eval.turn_timing compares the two; they must differ in time only.
    parallel = _assemble(lambda part: None)
    monkeypatch.setattr(context_assembly, "MAX_PARALLEL_SEARCHES", 1)

    assert _assemble(lambda part: None) == parallel
