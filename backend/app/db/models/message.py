import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.db.base import Base


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_id = Column(Integer, ForeignKey("sessions.id"))
    role = Column(String)  # 'user' or 'assistant'
    content = Column(Text)
    sources = Column(Text, nullable=True)
    feedback = Column(String, nullable=True)  # "up" / "down"
    feedback_comment = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)
    # The Langfuse trace that produced an assistant message (Day 24): thumbs up/down become scores on
    # it. NULL for user messages, messages older than Day 24 and every message while tracing is off.
    # 32 hex characters (an OpenTelemetry trace id).
    trace_id = Column(String(32), nullable=True)

    session = relationship("Session", back_populates="messages")
