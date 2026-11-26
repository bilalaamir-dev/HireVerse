import asyncio
from collections.abc import Awaitable, Callable
from uuid import UUID

from app.core.errors import InterviewConflict, InvalidAudio, InvalidTransition, ServiceError
from app.schemas.interview import AnswerRequest
from app.services.interview_service import InterviewService

Emit = Callable[[dict], Awaitable[None]]


class RealtimeInterviewController:
    """Bind completed speech turns to persisted question IDs, independent of the RTC SDK."""

    def __init__(self, interview_id: UUID, interviews: InterviewService, emit: Emit):
        self.interview_id = interview_id
        self.interviews = interviews
        self.emit = emit
        self.question_id: UUID | None = None
        self.completed = False
        self._lock = asyncio.Lock()

    async def _event(self, kind: str, **data) -> None:
        await self.emit({"type": kind, "interview_id": str(self.interview_id), **data})

    async def current_question(self) -> str:
        session = await self.interviews.get(self.interview_id)
        if session.status != "active" or session.current_question is None:
            self.question_id = None
            self.completed = True
            return await self.finish()
        self.question_id = session.current_question.id
        await self._event("question", question=session.current_question.model_dump(mode="json"))
        return session.current_question.text

    async def answer(self, question_id: UUID | None, transcript: str) -> str:
        transcript = transcript.strip()
        if not transcript or len(transcript) > 20000:
            raise InvalidAudio()
        async with self._lock:
            if self.completed:
                raise InvalidTransition()
            if question_id is None or question_id != self.question_id:
                raise InterviewConflict()
            await self._event("evaluating", question_id=str(question_id))
            try:
                response = await self.interviews.answer(
                    self.interview_id,
                    AnswerRequest(question_id=question_id, answer_text=transcript),
                )
            except InterviewConflict:
                # Another transport may have answered; reload instead of writing to the next turn.
                await self.current_question()
                raise
            await self._event(
                "answer_evaluated",
                transcript=response.transcript,
                evaluation=response.evaluation.model_dump(mode="json"),
            )
            if response.status == "completed":
                self.question_id = None
                self.completed = True
                return await self.finish()
            self.question_id = response.next_question.id
            await self._event("question", question=response.next_question.model_dump(mode="json"))
            return response.next_question.text

    async def finish(self) -> str:
        try:
            summary = await self.interviews.summary(self.interview_id)
        except ServiceError:
            await self._event(
                "completed",
                message="Interview saved. Request the report from the summary endpoint.",
            )
            return "Your interview is complete and saved. Your report can be requested separately."
        await self._event("completed", summary=summary.model_dump(mode="json"))
        return (
            f"Your interview is complete. Your overall practice score is "
            f"{summary.overall_score:g} out of ten. Your report has been saved."
        )
