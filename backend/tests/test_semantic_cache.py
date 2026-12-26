"""G6: the cache must never serve one user's answer to another user; Day 27: only to the same question."""
import json
from typing import Any, Dict

import pytest

from app.services.caches.semantic_cache import SemanticCache, _cache_key, normalize_question
from tests.fakes import FakeRedis


QUERY = "summarize chapter 2"
USER_A = 1
USER_B = 2
SCOPE = "unassigned"  # Day 18: a chat outside any project, no instructions


def _answer(owner: str) -> Dict[str, Any]:
    return {
        "answer": f"{owner}'s answer",
        "sources": [{"file_name": f"{owner}_thesis.pdf", "text": f"{owner}'s private text"}],
    }


@pytest.fixture
def redis_stub() -> FakeRedis:
    return FakeRedis()


@pytest.fixture
def cache(redis_stub: FakeRedis) -> SemanticCache:
    return SemanticCache(redis_client=redis_stub)


def test_query_cached_for_user_a_misses_for_user_b(cache: SemanticCache) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=3, mode="quick", scope_key=SCOPE)

    assert cache.lookup(QUERY, user_id=USER_B, user_doc_version=3, mode="quick", scope_key=SCOPE) is None


def test_users_at_doc_version_zero_stay_isolated(cache: SemanticCache) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)

    assert cache.lookup(QUERY, user_id=USER_B, user_doc_version=0, mode="quick", scope_key=SCOPE) is None

    cache.store(QUERY, _answer("B"), user_id=USER_B, user_doc_version=0, mode="quick", scope_key=SCOPE)
    hit = cache.lookup(QUERY, user_id=USER_B, user_doc_version=0, mode="quick", scope_key=SCOPE)
    assert hit is not None
    assert hit["answer"] == "B's answer"


def test_same_user_same_scope_hits(cache: SemanticCache) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)

    hit = cache.lookup(QUERY, user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)
    assert hit is not None
    assert hit["answer"] == "A's answer"


def test_doc_version_zero_is_a_real_filter(cache: SemanticCache) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)

    assert cache.lookup(QUERY, user_id=USER_A, user_doc_version=1, mode="quick", scope_key=SCOPE) is None


def test_different_mode_misses(cache: SemanticCache) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)

    assert cache.lookup(QUERY, user_id=USER_A, user_doc_version=0, mode="detailed", scope_key=SCOPE) is None


def test_an_answer_from_one_scope_never_replays_in_another(cache: SemanticCache) -> None:
    # Day 18: the same user, the same question, the same doc_version, but project A's answer cites
    # project A's files; project B, a chat outside projects, and A with edited instructions all miss.
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key="p:1")

    for other in ("p:2", SCOPE, "all", "p:1:iabc"):
        assert cache.lookup(QUERY, user_id=USER_A, user_doc_version=0, mode="quick", scope_key=other) is None, other
    assert cache.lookup(QUERY, user_id=USER_A, user_doc_version=0, mode="quick", scope_key="p:1") is not None


def test_entries_written_before_scopes_existed_never_match(cache: SemanticCache, redis_stub: FakeRedis) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)
    entries = json.loads(redis_stub.store[_cache_key(USER_A)])
    for entry in entries:
        del entry["scope"]  # the shape stored before Day 18
    redis_stub.store[_cache_key(USER_A)] = json.dumps(entries)

    assert cache.lookup(QUERY, user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE) is None


def test_entries_are_stored_under_a_per_user_key(cache: SemanticCache, redis_stub: FakeRedis) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)
    cache.store(QUERY, _answer("B"), user_id=USER_B, user_doc_version=0, mode="quick", scope_key=SCOPE)

    assert set(redis_stub.store) == {_cache_key(USER_A), _cache_key(USER_B)}


def _hits(cache: SemanticCache, stored: str, asked: str) -> bool:
    cache.store(stored, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)
    return cache.lookup(asked, user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE) is not None


@pytest.mark.parametrize("stored, asked", [
    ("What is gradient descent?", "what is gradient descent"),  # s-11: cosine 0.861, missed at 0.92
    ("What is a GRU?", "  what\tis\na\u00a0GRU?"),
    ("Explain the \"vanishing gradient\", please.", "explain the vanishing gradient please"),
    ("What is a \u201cGRU?\u201d", "what is a 'gru'"),
    ("STRASSE", "stra\u00dfe"),  # casefold, not lower
])
def test_case_punctuation_and_whitespace_variants_hit(cache: SemanticCache, stored: str, asked: str) -> None:
    assert _hits(cache, stored, asked)


@pytest.mark.parametrize("stored, asked", [
    # d-16: cosine 0.979, served as a hit at 0.92
    ("When should I use a GRU instead of an LSTM?", "When should I use an LSTM instead of a GRU?"),
    ("What is C?", "What is C#?"),
    ("What is C?", "What is C++?"),
    ("Is x > 5?", "Is x < 5?"),
    ("Round 2.5", "Round 25"),
    ("What is n!?", "What is n?"),
    ("What is f'?", "What is f?"),
    ("What does : mean?", "What does ; mean?"),
    ("What is stemming?", "can you tell me what stemming is"),  # s-28: same intent, missed until Day 32
])
def test_other_questions_miss(cache: SemanticCache, stored: str, asked: str) -> None:
    assert not _hits(cache, stored, asked)


def test_normalizing_twice_changes_nothing() -> None:
    once = normalize_question(" What is  a \"GRU\"?.. ")
    assert once == "what is a gru" == normalize_question(once)


def test_entries_with_an_embedding_but_no_question_never_match(cache: SemanticCache, redis_stub: FakeRedis) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)
    entries = json.loads(redis_stub.store[_cache_key(USER_A)])
    for entry in entries:  # the shape stored before Day 27
        del entry["question"]
        entry.update(query=QUERY, embedding=[1.0, 0.0])
    redis_stub.store[_cache_key(USER_A)] = json.dumps(entries)

    assert cache.lookup(QUERY, user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE) is None


def test_foreign_entry_under_a_users_key_is_ignored(cache: SemanticCache, redis_stub: FakeRedis) -> None:
    cache.store(QUERY, _answer("A"), user_id=USER_A, user_doc_version=0, mode="quick", scope_key=SCOPE)
    # Simulate a bug that writes user A's entries under user B's key.
    redis_stub.store[_cache_key(USER_B)] = redis_stub.store[_cache_key(USER_A)]

    assert cache.lookup(QUERY, user_id=USER_B, user_doc_version=0, mode="quick", scope_key=SCOPE) is None
