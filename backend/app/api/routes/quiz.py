import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_services
from app.api.routes.projects import PROJECT_NOT_FOUND
from app.db.models import User
from app.schemas.quiz import QuizRequest, QuizResponse, QuizSourceOut
from app.services import project_service
from app.services.container import Services
from app.services.project_service import ProjectNotFound
from app.services.quiz_service import NoQuizContext, generate_project_quiz, generate_quiz_text

logger = logging.getLogger("rag_assistant.api.quiz")
router = APIRouter(tags=["Quiz"])


@router.post("/quiz", response_model=QuizResponse)
def generate_quiz(
    body: QuizRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    services: Services = Depends(get_services),
) -> QuizResponse:
    """A multiple-choice quiz: from general knowledge, or (``project_id``, Day 20) only from that
    project's files, with the files and pages it used. Another user's project → 404; an archived one
    is allowed (nothing is stored in it). Nothing on the topic in the project → 422."""
    user_id = current_user.id
    doc_version = current_user.doc_version
    project: tuple[int, str] | None = None  # (id, name), read before the session lets go of its rows
    if body.project_id is not None:
        try:
            owned = project_service.require_owned(db, user_id, body.project_id)
        except ProjectNotFound:
            raise HTTPException(status_code=404, detail=PROJECT_NOT_FOUND)
        project = (owned.id, owned.name)
    # Hand the pooled connection back before the slow part: retrieval opens its own session, and the
    # LLM call needs none (B14: no connection held while waiting on Gemini).
    db.rollback()

    logger.info("Generating a %s quiz for user %s (project %s)", body.difficulty.value, user_id, body.project_id)
    sources: list[QuizSourceOut] = []
    try:
        if project is None:
            questions = generate_quiz_text(
                services.llm_client, body.topic, body.num_questions, body.difficulty.value, body.include_answers,
                user_id=user_id, prompts=services.prompts, tracer=services.tracer,
            )
        else:
            quiz = generate_project_quiz(
                services.llm_client,
                services.retrieval_service,
                user_id=user_id,
                doc_version=doc_version,
                project_id=project[0],
                project_name=project[1],
                topic=body.topic,
                num_questions=body.num_questions,
                difficulty=body.difficulty.value,
                include_answers=body.include_answers,
                prompts=services.prompts,
                tracer=services.tracer,
            )
            questions = quiz.text
            sources = [QuizSourceOut(file_name=s.file_name, pages=s.pages) for s in quiz.sources]
    except NoQuizContext as e:
        raise HTTPException(status_code=422, detail=str(e))
    except RuntimeError:
        logger.exception("LLM error in /quiz")
        raise HTTPException(status_code=503, detail="Quiz generation service is temporarily unavailable.")

    return QuizResponse(
        topic=body.topic,
        difficulty=body.difficulty,
        num_questions=body.num_questions,
        questions=questions,
        has_answers=body.include_answers,
        project_id=project[0] if project else None,
        project_name=project[1] if project else None,
        sources=sources,
    )
