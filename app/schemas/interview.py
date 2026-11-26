from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


def utcnow() -> datetime:
    return datetime.now(UTC)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StartInterview(StrictModel):
    job_role: str = Field(min_length=2, max_length=150)
    job_level: str = Field(default="junior", min_length=2, max_length=80)
    total_questions: int = Field(default=3, ge=1, le=20)
    max_followups_per_question: int = Field(default=1, ge=0, le=2)


class Question(StrictModel):
    id: UUID = Field(default_factory=uuid4)
    text: str = Field(min_length=1, max_length=2000)
    topic: str = Field(min_length=1, max_length=150)
    number: int = Field(ge=1)
    is_followup: bool = False


class GeneratedQuestion(StrictModel):
    text: str = Field(min_length=1, max_length=2000)
    topic: str = Field(min_length=1, max_length=150)


class Evaluation(StrictModel):
    score: int = Field(ge=1, le=10)
    feedback: str = Field(min_length=1, max_length=3000)
    strengths: list[str] = Field(default_factory=list, max_length=10)
    improvements: list[str] = Field(default_factory=list, max_length=10)
    follow_up_question: str | None = Field(default=None, min_length=1, max_length=2000)


class AnswerRequest(StrictModel):
    # Required so a retry cannot accidentally answer the NEXT question.
    question_id: UUID
    answer_text: str = Field(min_length=1, max_length=20000)


class Turn(StrictModel):
    question: Question
    answer_text: str
    evaluation: Evaluation
    answered_at: datetime = Field(default_factory=utcnow)


class InterviewSummary(StrictModel):
    overall_score: float = Field(ge=1, le=10)
    feedback: str = Field(min_length=1, max_length=5000)
    strengths: list[str] = Field(max_length=10)
    improvements: list[str] = Field(max_length=10)
    hiring_recommendation: Literal["needs_practice", "promising", "strong"]


class InterviewSession(StartInterview):
    id: UUID = Field(default_factory=uuid4)
    status: Literal["active", "completed"] = "active"
    current_question: Question | None = None
    questions_asked: int = Field(default=0, ge=0)
    current_followups: int = Field(default=0, ge=0)
    turns: list[Turn] = Field(default_factory=list)
    summary: InterviewSummary | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AnswerResponse(StrictModel):
    interview_id: UUID
    status: Literal["active", "completed"]
    transcript: str
    evaluation: Evaluation
    next_question: Question | None


class TTSRequest(StrictModel):
    text: str = Field(min_length=1, max_length=5000)
