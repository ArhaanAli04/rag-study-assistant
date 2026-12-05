from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class QuizDifficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"

class QuizRequest(BaseModel):
    # The limits the Quiz page already enforces (Day 20): a blank topic or 50 questions is refused
    # here instead of reaching the model.
    topic: str = Field(..., min_length=1, max_length=200)
    num_questions: int = Field(default=5, ge=3, le=10)
    difficulty: QuizDifficulty = QuizDifficulty.MEDIUM
    include_answers: bool = False  # True if you want answers
    # Day 20: write the quiz only from this project's files; None = general knowledge.
    project_id: Optional[int] = None


class QuizSourceOut(BaseModel):
    file_name: str
    pages: List[int]


class QuizResponse(BaseModel):
    topic: str
    difficulty: QuizDifficulty
    num_questions: int
    questions: str
    has_answers: bool
    project_id: Optional[int] = None
    project_name: Optional[str] = None
    # The files (and pages) a project quiz was written from; empty for a general-knowledge quiz.
    sources: List[QuizSourceOut] = []
