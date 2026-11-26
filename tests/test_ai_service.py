import asyncio
import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AIError
from app.schemas.interview import Evaluation, GeneratedQuestion, InterviewSession, Question, Turn
from app.services.ai_service import AIService


def test_structured_generation_uses_configured_local_model():
    def handler(request):
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        body = json.loads(request.content)
        assert body["model"] == "qwen2.5:3b"
        assert body["stream"] is False
        assert body["keep_alive"] == "10m"
        assert body["options"]["num_predict"] == 256
        assert "properties" in body["format"]
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": json.dumps(
                        {
                            "text": "What is dependency injection?",
                            "topic": "design",
                        }
                    )
                }
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await AIService(client, Settings()).question(
                InterviewSession(job_role="Developer")
            )
            assert isinstance(result, GeneratedQuestion)

    asyncio.run(run())


@pytest.mark.parametrize("text", ["I don't know.", "I DO NOT KNOW", "  idk  ", "No idea!"])
def test_known_nonanswers_receive_one_without_contacting_model(text):
    def handler(request):
        raise AssertionError("No LLM call is needed for a known nonanswer")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await AIService(client, Settings()).evaluate(
                InterviewSession(job_role="Developer"),
                Question(text="Explain indexes", topic="databases", number=1),
                text,
            )
            assert result.score == 1
            assert result.strengths == []

    asyncio.run(run())


def test_invalid_model_json_is_rejected():
    async def run():
        transport = httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"message": {"content": '{"text":"missing topic"}'}}
            )
        )
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(AIError):
                await AIService(client, Settings()).question(InterviewSession(job_role="Developer"))

    asyncio.run(run())


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"message": None},
        {"message": {"content": []}},
        {
            "done_reason": "length",
            "message": {"content": '{"text":"Valid but incomplete","topic":"SQL"}'},
        },
    ],
)
def test_malformed_and_token_limited_provider_responses_are_service_errors(payload):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
        ) as client:
            with pytest.raises(AIError):
                await AIService(client, Settings()).question(InterviewSession(job_role="Developer"))

    asyncio.run(run())


def test_question_adapts_to_recent_answers_without_sending_entire_transcripts():
    session = InterviewSession(job_role="Developer")
    for index in range(6):
        session.turns.append(
            Turn(
                question=Question(text=f"Question {index}", topic="SQL", number=index + 1),
                answer_text=f"answer {index} " + "x" * 20000,
                evaluation=Evaluation(score=6, feedback="Needs a worked example."),
            )
        )

    def handler(request):
        body = json.loads(request.content)
        context = json.loads(body["messages"][1]["content"].split("\n", 1)[1])
        assert len(context["previous_questions"]) == 6
        assert context["covered_topics"] == ["SQL"]
        assert len(context["recent_answers"]) == 4
        assert context["recent_answers"][0]["answer_excerpt"].startswith("answer 2 ")
        assert all(len(turn["answer_excerpt"]) == 1000 for turn in context["recent_answers"])
        assert all(turn["answer_truncated"] for turn in context["recent_answers"])
        return httpx.Response(
            200, json={"message": {"content": '{"text":"Explain joins","topic":"SQL"}'}}
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await AIService(client, Settings()).question(session)
        assert len(session.turns[0].answer_text) > 20000  # Stored evidence was not trimmed.

    asyncio.run(run())


def test_followup_evaluation_includes_original_question():
    parent = Question(text="Explain indexes.", topic="SQL", number=1)
    session = InterviewSession(
        job_role="Developer",
        turns=[
            Turn(
                question=parent,
                answer_text="They speed up reads.",
                evaluation=Evaluation(score=6, feedback="Explain the tradeoff."),
            )
        ],
    )

    def handler(request):
        body = json.loads(request.content)
        assert body["options"]["num_predict"] == 768
        context = json.loads(body["messages"][1]["content"].split("\n", 1)[1])
        assert context["parent_question"] == parent.text
        return httpx.Response(
            200, json={"message": {"content": '{"score":7,"feedback":"Good tradeoff."}'}}
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await AIService(client, Settings()).evaluate(
                session,
                Question(text="What is the cost?", topic="SQL", number=1, is_followup=True),
                "Extra storage and write overhead.",
            )

    asyncio.run(run())


def test_provider_limits_concurrency_and_recovers_after_queue_timeout(caplog):
    from app.core.errors import AIBusyError

    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return httpx.Response(
                200, json={"message": {"content": '{"text":"Private output","topic":"SQL"}'}}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ai = AIService(
                client, Settings(llm_max_concurrent_requests=1, llm_queue_timeout_seconds=0.02)
            )
            session = InterviewSession(job_role="Private role")
            first = asyncio.create_task(ai.question(session))
            await asyncio.wait_for(entered.wait(), timeout=1)
            try:
                with pytest.raises(AIBusyError):
                    await ai.question(session)
                assert calls == 1
            finally:
                release.set()
                await first
            await ai.question(session)
            assert calls == 2

    with caplog.at_level("INFO", logger="app.services.llm_provider"):
        asyncio.run(run())
    assert "task=GeneratedQuestion outcome=ok" in caplog.text
    assert "Private role" not in caplog.text
    assert "Private output" not in caplog.text


def test_cancelled_provider_request_releases_its_slot():
    async def run():
        entered = asyncio.Event()
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                entered.set()
                await asyncio.Event().wait()
            return httpx.Response(
                200, json={"message": {"content": '{"text":"Explain SQL","topic":"SQL"}'}}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ai = AIService(client, Settings(llm_max_concurrent_requests=1))
            session = InterviewSession(job_role="Developer")
            task = asyncio.create_task(ai.question(session))
            await asyncio.wait_for(entered.wait(), timeout=1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert await asyncio.wait_for(ai.question(session), timeout=1)

    asyncio.run(run())


def test_failed_provider_request_releases_its_slot():
    async def run():
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.ReadTimeout("Private provider details", request=request)
            return httpx.Response(
                200, json={"message": {"content": '{"text":"Explain SQL","topic":"SQL"}'}}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ai = AIService(client, Settings(llm_max_concurrent_requests=1))
            session = InterviewSession(job_role="Developer")
            with pytest.raises(AIError):
                await ai.question(session)
            assert await asyncio.wait_for(ai.question(session), timeout=1)

    asyncio.run(run())
