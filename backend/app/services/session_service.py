"""Chat sessions and their messages, for the chat pipeline (its only caller).

Nothing here commits (CO6, Day 16): every database round trip crosses Render → Supabase (~63 ms), so
the pipeline groups a step's writes into one transaction and commits once. Writes flush, which sends
the INSERT and reads the new id back (RETURNING) without ending the transaction.
"""
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session as DBSession

from app.db.models import Message, Session as ChatSession
from app.db.repositories import messages as messages_repo

# Sessions start with this topic; the pipeline tags them while they still carry it.
DEFAULT_TOPIC = "General"


def get_or_create_session(
    db: DBSession,
    user_id: int,
    session_id: Optional[int],
    first_query: Optional[str],
    project_id: Optional[int] = None,
) -> Tuple[ChatSession, bool]:
    """(the user's session `session_id`, False), or (a new one, True). The frontend sends 0 for a new
    chat, so 0 / None skip the lookup; an id that isn't this user's also gets a new session.

    ``project_id`` applies to a new session only (already checked by the caller); an existing session
    keeps its own project."""
    if session_id:
        existing = (
            db.query(ChatSession)
            .filter(ChatSession.id == session_id, ChatSession.user_id == user_id)
            .first()
        )
        if existing:
            return existing, False

    title = (first_query[:60] + "...") if first_query else "New session"
    created = ChatSession(user_id=user_id, title=title, topic=DEFAULT_TOPIC, project_id=project_id)
    db.add(created)
    db.flush()
    return created, True


def add_message(
    db: DBSession,
    session_id: int,
    user_id: int,
    role: str,
    content: str,
    sources: str | None = None,
    trace_id: str | None = None,
) -> int:
    """Store one turn (flushed, not committed: the caller commits) and return its id.

    The id is the SSE message_id frame's payload. Day 13: the raw INSERT + cursor.lastrowid this
    replaced returned no row id on Postgres; the repository reads it back with RETURNING. ``trace_id``
    (Day 24) goes in the same INSERT: the assistant message's link to its Langfuse trace.
    """
    message = messages_repo.add(
        db, session_id=session_id, user_id=user_id, role=role, content=content, sources=sources, trace_id=trace_id,
    )
    return message.id


# CO4 (Day 24, Decision 2A): the history sent with a turn is trimmed in blocks, not one message per
# turn. Up to HISTORY_MAX prior messages are kept; past that the oldest are dropped HISTORY_BLOCK at a
# time, so the window holds 20–30 messages (never fewer than the 20 it always held before Day 24) and,
# between two trims, only grows at its end: every turn's prompt starts with the previous turn's history,
# the prefix Gemini's implicit cache reuses. A one-by-one slide changed the first message every turn.
HISTORY_MAX = 30
HISTORY_BLOCK = 10


def history_start(total_messages: int) -> int:
    """Index of the oldest prior message the window keeps: 0 up to HISTORY_MAX messages, then a multiple
    of HISTORY_BLOCK that leaves HISTORY_MAX - HISTORY_BLOCK < kept ≤ HISTORY_MAX."""
    if total_messages <= HISTORY_MAX:
        return 0
    blocks = -(-(total_messages - HISTORY_MAX) // HISTORY_BLOCK)  # ceiling division
    return blocks * HISTORY_BLOCK


def get_recent_messages(db: DBSession, session_id: int) -> List[Message]:
    """The session's prior messages for the prompt, oldest first, block-trimmed (above); one query.

    Called before the current question is stored, so ``total`` counts prior messages only."""
    newest_first, total = messages_repo.recent_with_total(db, session_id, HISTORY_MAX)
    kept = total - history_start(total)
    return list(reversed(newest_first[:kept]))
