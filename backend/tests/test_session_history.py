"""Day 24 (CO4, Decision 2A): the history sent with a turn is trimmed in blocks of 10, keeping 20–30
messages, so between trims it only grows at its end and consecutive prompts share their prefix."""
from typing import Any, List

import pytest

from app.db.repositories import users as users_repo
from app.db.session import SessionLocal
from app.services.session_service import (
    HISTORY_BLOCK,
    HISTORY_MAX,
    add_message,
    get_or_create_session,
    get_recent_messages,
    history_start,
)
from tests.conftest import Account


@pytest.mark.parametrize(
    ("total", "start"),
    [(0, 0), (1, 0), (20, 0), (30, 0), (31, 10), (40, 10), (41, 20), (50, 20), (51, 30)],
)
def test_the_window_starts_at_a_block_boundary(total: int, start: int) -> None:
    assert history_start(total) == start
    kept = total - start
    # Never fewer than the 20 messages sent before Day 24 (once there are that many), never more than 30.
    assert kept == total if total <= HISTORY_MAX else HISTORY_MAX - HISTORY_BLOCK < kept <= HISTORY_MAX


def test_between_trims_the_window_only_grows_at_its_end() -> None:
    """The prefix property: while the start doesn't move, each turn's history extends the previous one."""
    for total in range(0, 120):
        if history_start(total + 1) == history_start(total):
            continue
        # A trim: the start jumps by exactly one block, and only when the window would pass HISTORY_MAX.
        assert history_start(total + 1) - history_start(total) == HISTORY_BLOCK
        assert total + 1 - history_start(total) > HISTORY_MAX


def _session_with(account: Account, count: int) -> int:
    with SessionLocal() as db:
        user_id = users_repo.get_by_email(db, account.email).id
        session, _ = get_or_create_session(db, user_id, 0, "message 0")
        for n in range(count):
            add_message(db, session.id, user_id, role="user" if n % 2 == 0 else "assistant", content=f"message {n}")
        db.commit()
        return session.id


def _history(session_id: int) -> List[str]:
    with SessionLocal() as db:
        return [m.content for m in get_recent_messages(db, session_id)]


@pytest.mark.parametrize(("count", "first_kept"), [(0, None), (5, 0), (30, 0), (31, 10), (45, 20)])
def test_the_prompt_history_is_block_trimmed_oldest_first(
    client: Any, account: Account, count: int, first_kept: Any
) -> None:
    history = _history(_session_with(account, count))

    if first_kept is None:
        assert history == []
    else:
        assert history == [f"message {n}" for n in range(first_kept, count)]


def test_consecutive_turns_extend_the_same_history_until_a_trim(client: Any, account: Account) -> None:
    session_id = _session_with(account, 32)  # window starts at 10 (32 → 22 kept)
    before = _history(session_id)

    with SessionLocal() as db:
        user_id = users_repo.get_by_email(db, account.email).id
        add_message(db, session_id, user_id, role="user", content="message 32")
        add_message(db, session_id, user_id, role="assistant", content="message 33")
        db.commit()
    after = _history(session_id)

    assert after[: len(before)] == before  # the previous turn's history is the new one's prefix
    assert after[len(before):] == ["message 32", "message 33"]
