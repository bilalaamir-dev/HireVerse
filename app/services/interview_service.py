from uuid import UUID

from app.core.errors import ConfigurationError, InterviewConflict, InvalidTransition
from app.repositories.interviews import SupabaseInterviewRepository
from app.schemas.interview import (
    AnswerRequest,
    AnswerResponse,
    InterviewSession,
    InterviewSummary,
    Question,
    StartInterview,
    Turn,
    utcnow,
)
from app.services.ai_service import AIService


class InterviewService:
    def __init__(self, repository: SupabaseInterviewRepository, ai: AIService):
        self.repository = repository
        self.ai = ai

    async def start(self, request: StartInterview) -> InterviewSession:
        if not self.repository.configured:
            raise ConfigurationError()
        session = InterviewSession(**request.model_dump())
        generated = await self.ai.question(session)
        session.current_question = Question(**generated.model_dump(), number=1)
        session.questions_asked = 1
        await self.repository.create(session)
        return session

    async def get(self, interview_id: UUID) -> InterviewSession:
        return (await self.repository.get(interview_id)).session

    async def answer(self, interview_id: UUID, request: AnswerRequest) -> AnswerResponse:
        stored = await self.repository.get(interview_id)
        session = stored.session
        question = session.current_question
        if session.status != "active" or question is None:
            raise InvalidTransition()
        if question.id != request.question_id:
            raise InterviewConflict()
        evaluation = await self.ai.evaluate(session, question, request.answer_text)
        session.turns.append(
            Turn(question=question, answer_text=request.answer_text, evaluation=evaluation)
        )
        if (
            evaluation.follow_up_question
            and session.current_followups < session.max_followups_per_question
        ):
            session.current_followups += 1
            session.current_question = Question(
                text=evaluation.follow_up_question,
                topic=question.topic,
                number=question.number,
                is_followup=True,
            )
        elif session.questions_asked < session.total_questions:
            generated = await self.ai.question(session)
            session.questions_asked += 1
            session.current_followups = 0
            session.current_question = Question(
                **generated.model_dump(), number=session.questions_asked
            )
        else:
            session.status = "completed"
            session.current_question = None
        session.updated_at = utcnow()
        # Answer, evaluation, and next question are committed together or not at all.
        await self.repository.save(session, stored.revision)
        return AnswerResponse(
            interview_id=session.id,
            status=session.status,
            transcript=request.answer_text,
            evaluation=evaluation,
            next_question=session.current_question,
        )

    async def summary(self, interview_id: UUID) -> InterviewSummary:
        stored = await self.repository.get(interview_id)
        session = stored.session
        if session.status != "completed" or not session.turns:
            raise InvalidTransition()
        if session.summary is not None:
            return session.summary
        session.summary = await self.ai.summarize(session)
        session.updated_at = utcnow()
        try:
            await self.repository.save(session, stored.revision)
        except InterviewConflict:
            # Concurrent report generation may have already saved a valid report.
            # Return that authoritative result, never the losing model response.
            winner = (await self.repository.get(interview_id)).session
            if winner.status == "completed" and winner.summary is not None:
                return winner.summary
            raise
        return session.summary
