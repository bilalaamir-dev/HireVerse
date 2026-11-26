import asyncio
from uuid import uuid4

import pytest

from app.core.errors import AIError, InterviewConflict, InvalidAudio
from app.realtime.controller import RealtimeInterviewController
from app.schemas.interview import StartInterview


def test_realtime_question_answer_and_report_use_same_persistent_lifecycle(backend):
    client, _, _, _ = backend

    async def run():
        service = client.app.state.interviews
        session = await service.start(StartInterview(job_role="Developer", total_questions=1))
        events = []

        async def emit(event):
            events.append(event)

        controller = RealtimeInterviewController(session.id, service, emit)
        assert await controller.current_question() == session.current_question.text
        spoken = await controller.answer(controller.question_id, "An index speeds up reads.")
        assert "complete" in spoken
        assert controller.completed
        persisted = await service.get(session.id)
        assert persisted.status == "completed"
        assert persisted.summary.overall_score == 6
        assert [event["type"] for event in events] == [
            "question",
            "evaluating",
            "answer_evaluated",
            "completed",
        ]
        assert all(event["interview_id"] == str(session.id) for event in events)

    asyncio.run(run())


def test_realtime_stale_or_duplicate_question_cannot_answer_next_turn(backend):
    client, *_ = backend

    async def run():
        service = client.app.state.interviews
        session = await service.start(StartInterview(job_role="Developer", total_questions=2))

        async def emit(event):
            pass

        controller = RealtimeInterviewController(session.id, service, emit)
        await controller.current_question()
        old_id = controller.question_id
        await controller.answer(old_id, "An index speeds up reads.")
        with pytest.raises(InterviewConflict):
            await controller.answer(old_id, "duplicate")
        assert len((await service.get(session.id)).turns) == 1

    asyncio.run(run())


def test_realtime_detects_answer_from_another_transport_and_reloads_question(backend):
    client, *_ = backend

    async def run():
        from app.schemas.interview import AnswerRequest

        service = client.app.state.interviews
        session = await service.start(StartInterview(job_role="Developer", total_questions=2))
        events = []

        async def emit(event):
            events.append(event)

        controller = RealtimeInterviewController(session.id, service, emit)
        await controller.current_question()
        old_id = controller.question_id
        await service.answer(
            session.id, AnswerRequest(question_id=old_id, answer_text="HTTP answer")
        )
        with pytest.raises(InterviewConflict):
            await controller.answer(old_id, "Late speech transcript")
        assert controller.question_id != old_id
        assert len((await service.get(session.id)).turns) == 1

    asyncio.run(run())


def test_realtime_summary_failure_does_not_lose_completed_answers(backend):
    client, _, ai, _ = backend

    async def fail_summary(session):
        raise AIError()

    ai.summarize = fail_summary

    async def run():
        service = client.app.state.interviews
        session = await service.start(StartInterview(job_role="Developer", total_questions=1))
        events = []

        async def emit(event):
            events.append(event)

        controller = RealtimeInterviewController(session.id, service, emit)
        await controller.current_question()
        speech = await controller.answer(controller.question_id, "A valid answer")
        assert "separately" in speech
        assert (await service.get(session.id)).status == "completed"
        assert events[-1]["type"] == "completed"

    asyncio.run(run())


def test_realtime_rejects_empty_and_overlong_transcripts(backend):
    client, *_ = backend

    async def run():
        async def emit(event):
            pass

        controller = RealtimeInterviewController(uuid4(), client.app.state.interviews, emit)
        for text in ("  ", "x" * 20001):
            with pytest.raises(InvalidAudio):
                await controller.answer(uuid4(), text)

    asyncio.run(run())
