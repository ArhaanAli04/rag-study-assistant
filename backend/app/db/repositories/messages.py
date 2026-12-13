from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import Message


def add(
    db: Session,
    session_id: int,
    user_id: int,
    role: str,
    content: str,
    sources: str | None,
    trace_id: str | None = None,
) -> Message:
    message = Message(
        session_id=session_id, user_id=user_id, role=role, content=content, sources=sources or "", trace_id=trace_id,
    )
    db.add(message)
    # flush, not lastrowid: on Postgres a cursor's lastrowid is not the new row's id, while the
    # ORM reads it back (RETURNING) on every backend. The SSE message_id frame depends on it.
    db.flush()
    return message


def recent_with_total(db: Session, session_id: int, limit: int) -> tuple[list[Message], int]:
    """The session's newest `limit` messages (newest first) and how many messages it has in all, in one
    query: COUNT(*) OVER () rides along on every row, so the window choice costs no extra round trip."""
    total_messages = func.count().over().label("total_messages")
    rows = (
        db.query(Message, total_messages)
        .filter(Message.session_id == session_id)
        .order_by(Message.id.desc())
        .limit(limit)
        .all()
    )
    return [row[0] for row in rows], (rows[0][1] if rows else 0)


def get_owned(db: Session, message_id: int, user_id: int) -> Message | None:
    return db.query(Message).filter(Message.id == message_id, Message.user_id == user_id).first()


def list_for_session(db: Session, session_id: int) -> list[Message]:
    return db.query(Message).filter(Message.session_id == session_id).order_by(Message.timestamp.asc()).all()


def set_feedback(message: Message, feedback: str, comment: str) -> None:
    message.feedback = feedback
    message.feedback_comment = comment


def previous_user_message(db: Session, message: Message) -> Message | None:
    """The user's question that an assistant message answered: the latest earlier user turn."""
    return (
        db.query(Message)
        .filter(Message.session_id == message.session_id, Message.role == "user", Message.id < message.id)
        .order_by(Message.id.desc())
        .first()
    )
