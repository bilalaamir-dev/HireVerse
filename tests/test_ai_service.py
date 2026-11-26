import asyncio
import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AIError
from app.schemas.interview import GeneratedQuestion, InterviewSession, Question
from app.services.ai_service import AIService


def test_structured_generation_uses_configured_local_model():
    def handler(request):
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        body = json.loads(request.content)
        assert body["model"] == "qwen2.5:3b"
        assert body["stream"] is False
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
