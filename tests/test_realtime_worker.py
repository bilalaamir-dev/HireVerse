import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.services.livekit_service import candidate_identity, room_name

agents = pytest.importorskip("livekit.agents")
worker = pytest.importorskip("app.realtime.worker")
ChatContext, ChatMessage, StopResponse = agents.ChatContext, agents.ChatMessage, agents.StopResponse


class Controller:
    def __init__(self):
        self.question_id = uuid4()
        self.completed = False
        self.answers = []
        self.events = []

    async def current_question(self):
        return "Explain an index."

    async def answer(self, question_id, transcript):
        self.answers.append((question_id, transcript))
        self.completed = True
        return "Your interview is complete."

    async def _event(self, kind, **data):
        self.events.append((kind, data))


class BoundAgent(worker.InterviewAgent):
    @property
    def session(self):
        return self.test_session


def test_worker_mutes_input_until_playout_and_never_accepts_an_answer_after_completion():
    async def run():
        controller = Controller()
        agent = BoundAgent(controller)
        audio = []
        spoken = []
        playout = asyncio.Event()

        class Handle:
            async def wait_for_playout(self):
                await playout.wait()

            def exception(self):
                return None

        def say(text, **kwargs):
            assert not agent.accepting_answers
            assert audio[-1] is False
            assert kwargs["allow_interruptions"] is False
            spoken.append(text)
            return Handle()

        agent.test_session = SimpleNamespace(
            input=SimpleNamespace(set_audio_enabled=audio.append), say=say
        )
        initial = asyncio.create_task(agent.on_enter())
        await asyncio.sleep(0)
        assert not agent.accepting_answers
        agent.capture_turn()
        assert agent.turn_question_id is None
        playout.set()
        await initial
        assert agent.accepting_answers
        assert audio[-1] is True
        agent.capture_turn()
        with pytest.raises(StopResponse):
            await agent.on_user_turn_completed(
                ChatContext(), ChatMessage(role="user", content=["  It speeds up lookup.  "])
            )
        assert controller.answers == [(controller.question_id, "It speeds up lookup.")]
        assert spoken == ["Explain an index.", "Your interview is complete."]
        assert not agent.accepting_answers
        assert audio[-1] is False
        with pytest.raises(StopResponse):
            await agent.on_user_turn_completed(
                ChatContext(), ChatMessage(role="user", content=["duplicate"])
            )
        assert len(controller.answers) == 1

    asyncio.run(run())


def test_worker_does_not_save_a_turn_that_started_before_listening():
    async def run():
        controller = Controller()
        agent = BoundAgent(controller)
        agent.capture_turn()
        agent.accepting_answers = True
        with pytest.raises(StopResponse):
            await agent.on_user_turn_completed(
                ChatContext(), ChatMessage(role="user", content=["background audio"])
            )
        assert not controller.answers

    asyncio.run(run())


def test_worker_builds_real_plugins_and_restricts_room_control_to_candidate(monkeypatch):
    async def run():
        identifier = uuid4()
        identity = candidate_identity(identifier)
        callbacks = []
        controls = {}
        started = {}

        def on(kind):
            def register(handler):
                controls[kind] = handler
                return handler

            return register

        async def fake_start(session, **kwargs):
            started.update(session=session, **kwargs)

        config = Settings(
            livekit_url="wss://example.livekit.cloud",
            livekit_api_key="test-key",
            livekit_api_secret="test-secret",
            deepgram_api_key="test-deepgram-key",
        )
        monkeypatch.setattr(worker, "settings", config)
        monkeypatch.setattr(worker.AgentSession, "start", fake_start)
        ctx = SimpleNamespace(
            job=SimpleNamespace(
                metadata=json.dumps(
                    {
                        "interview_id": str(identifier),
                        "participant_identity": identity,
                    }
                )
            ),
            room=SimpleNamespace(name=room_name(identifier), on=on),
            connect=AsyncMock(),
            wait_for_participant=AsyncMock(),
            add_shutdown_callback=callbacks.append,
            shutdown=lambda: None,
        )
        await worker.entrypoint(ctx)
        session = started["session"]
        try:
            assert isinstance(session.stt, worker.deepgram.STT)
            assert isinstance(session.tts, worker.BufferedDeepgramTTS)
            assert isinstance(session.vad, worker.silero.VAD)
            assert session.llm is None
            assert started["room_options"].participant_identity == identity
            assert started["record"] is False
            repeat = AsyncMock()
            started["agent"].repeat_question = repeat
            packet = SimpleNamespace(
                topic="hireverse.control",
                data=b'{"type":"repeat_question"}',
                participant=SimpleNamespace(identity="another-candidate"),
            )
            controls["data_received"](packet)
            await asyncio.sleep(0)
            repeat.assert_not_awaited()
            packet.participant.identity = identity
            controls["data_received"](packet)
            await asyncio.sleep(0)
            repeat.assert_awaited_once()
        finally:
            for callback in reversed(callbacks):
                await callback()
            await session.stt.aclose()
            await session.tts.aclose()

    asyncio.run(run())
