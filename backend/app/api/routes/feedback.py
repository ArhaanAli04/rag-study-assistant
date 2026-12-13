from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_services
from app.db.models import User
from app.db.repositories import failed_queries as failed_queries_repo, messages as messages_repo
from app.schemas.feedback import FeedbackRequest
from app.services.container import Services
from app.services.feedback_scores import score_failed_query, score_feedback

router = APIRouter(tags=["Feedback"])

NEGATIVE_FEEDBACK_REASON = "negative_feedback"


@router.post("/messages/{message_id}/feedback")
def submit_feedback(
    message_id: int,
    body: FeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    services: Services = Depends(get_services),
) -> Dict[str, Any]:
    """Submit thumbs up/down feedback for a message"""
    msg = messages_repo.get_owned(db, message_id, current_user.id)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")

    messages_repo.set_feedback(msg, body.feedback, body.comment or "")
    # Read before the commit, which expires the row (a read afterwards would be another SELECT).
    trace_id = msg.trace_id
    failed_query = None

    # A thumbs down is also logged as a failed query, against the question that led to the answer.
    if body.feedback == 'down':
        user_msg = messages_repo.previous_user_message(db, msg)
        if user_msg:
            failed_query = failed_queries_repo.add(
                db,
                user_id=current_user.id,
                session_id=msg.session_id,
                query=user_msg.content,
                reason=NEGATIVE_FEEDBACK_REASON,
                feedback='down',
                comment=body.comment or "",
            )

    db.flush()  # assigns the failed query's id; the same statements the commit would send
    failed_query_id = failed_query.id if failed_query is not None else None
    db.commit()

    # Day 24: mirrored in Langfuse after the commit, so a stored vote never depends on Langfuse. Queued,
    # never raised; a message without a trace id (older, or tracing off) is skipped silently.
    score_feedback(services.tracer, trace_id, message_id, body.feedback, body.comment)
    score_failed_query(services.tracer, trace_id, failed_query_id, NEGATIVE_FEEDBACK_REASON)

    return {"status": "ok", "message_id": message_id}


@router.get("/analytics/failed-queries")
def get_failed_queries(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    limit: int = 50
) -> List[Dict[str, Any]]:
    """Get recent failed queries for analysis"""
    return [
        {
            "id": fq.id,
            "query": fq.query,
            "confidence": fq.confidence,
            "reason": fq.reason,
            "comment": fq.comment,
            "timestamp": fq.timestamp.isoformat() if fq.timestamp else None,
            "session_id": fq.session_id
        }
        for fq in failed_queries_repo.list_recent(db, current_user.id, limit)
    ]
