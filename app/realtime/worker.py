"""Run with: python -m app.realtime.worker dev"""

import asyncio
import json
import logging
import sys
from uuid import UUID

import httpx
from livekit import agents, rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    APIConnectOptions,
    ChatContext,
    ChatMessage,
    SessionConnectOptions,
    StopResponse,
    TurnHandlingOptions,
    room_io,
)
from livekit.plugins import deepgram, silero

from app.core.config import get_settings
from app.core.errors import ServiceError
from app.realtime.controller import RealtimeInterviewController
from app.realtime.deepgram_tts import BufferedDeepgramTTS
from app.repositories.interviews import SupabaseInterviewRepository
from app.services.ai_service import AIService
from app.services.deepgram_service import DeepgramAudioService
from app.services.interview_service import InterviewService
from app.services.livekit_service import candidate_identity, require_realtime_settings, room_name

logger = logging.getLogger("hireverse.realtime")
settings = get_settings()
server = AgentServer()


class InterviewAgent(Agent):
    def __init__(self, controller: RealtimeInterviewController):
        # InterviewService calls local Ollama; there is no second conversational LLM.
        super().__init__(instructions="Conduct the persisted mock interview.", llm=None)
        self.controller = controller
        self.accepting_answers = False
        self.turn_question_id: UUID | None = None
        self.busy = asyncio.Lock()

    def capture_turn(self):
        self.turn_question_id = self.controller.question_id if self.accepting_answers else None

    async def speak(self, text: str):
        self.accepting_answers = False
        self.session.input.set_audio_enabled(False)
        await self.controller._event("listening", enabled=False)
        try:
            handle = self.session.say(text, allow_interruptions=False, add_to_chat_ctx=False)
            await handle.wait_for_playout()
            if handle.exception() is not None:
                raise handle.exception()
        finally:
            # A completed interview must not accept another answer.
            self.session.input.set_audio_enabled(not self.controller.completed)
        self.accepting_answers = not self.controller.completed
        await self.controller._event("listening", enabled=self.accepting_answers)

    async def on_enter(self):
        async with self.busy:
            await self.speak(await self.controller.current_question())

    async def repeat_question(self):
        if self.busy.locked():
            return
        async with self.busy:
            await self.speak(await self.controller.current_question())

    async def on_user_turn_completed(self, turn_ctx: ChatContext, new_message: ChatMessage):
        transcript = (new_message.text_content or "").strip()
        question_id = self.turn_question_id
        self.turn_question_id = None
        if not self.accepting_answers or question_id is None or not transcript:
            raise StopResponse()
        async with self.busy:
            self.accepting_answers = False
            self.session.input.set_audio_enabled(False)
            try:
                text = await self.controller.answer(question_id, transcript)
                await self.speak(text)
            except ServiceError as error:
                await self.controller._event("error", message=error.message)
                await self.speak(await self.controller.current_question())
        # The interview service already decided and spoke the response.
        raise StopResponse()

    async def on_user_turn_exceeded(self, event):
        if self.accepting_answers:
            self.session.input.set_audio_enabled(False)
            self.session.commit_user_turn()


@server.rtc_session(agent_name=settings.livekit_agent_name)
async def entrypoint(ctx: agents.JobContext):
    require_realtime_settings(settings)
    metadata = json.loads(ctx.job.metadata)
    interview_id = UUID(metadata["interview_id"])
    identity = candidate_identity(interview_id)
    if ctx.room.name != room_name(interview_id) or metadata.get("participant_identity") != identity:
        raise ValueError("Dispatch metadata does not match this interview room")

    await ctx.connect(auto_subscribe=agents.AutoSubscribe.AUDIO_ONLY)
    await ctx.wait_for_participant(identity=identity)

    async def emit(event: dict):
        await ctx.room.local_participant.publish_data(
            json.dumps(event).encode("utf-8"),
            reliable=True,
            topic="hireverse.events",
            destination_identities=[identity],
        )

    client = httpx.AsyncClient(timeout=30)
    ctx.add_shutdown_callback(client.aclose)
    interviews = InterviewService(
        SupabaseInterviewRepository(client, settings), AIService(client, settings)
    )
    controller = RealtimeInterviewController(interview_id, interviews, emit)
    interviewer = InterviewAgent(controller)
    session = AgentSession(
        stt=deepgram.STT(
            api_key=settings.deepgram_api_key.get_secret_value(),
            model=settings.deepgram_stt_model,
            language=settings.deepgram_language,
            endpointing_ms=300,
        ),
        tts=BufferedDeepgramTTS(DeepgramAudioService(client, settings)),
        vad=await asyncio.to_thread(silero.VAD.load),
        llm=None,
        conn_options=SessionConnectOptions(
            stt_conn_options=APIConnectOptions(timeout=30, liveness_timeout=30),
        ),
        turn_handling=TurnHandlingOptions(
            turn_detection="stt",
            interruption={"enabled": False},
            preemptive_generation={"enabled": False},
            user_turn_limit={"max_duration": settings.max_audio_seconds},
            endpointing={
                "min_delay": settings.realtime_endpointing_seconds,
                "max_delay": max(3.0, settings.realtime_endpointing_seconds),
            },
        ),
    )

    @session.on("user_state_changed")
    def capture_question(event):
        if event.new_state == "speaking":
            interviewer.capture_turn()

    tasks: set[asyncio.Task] = set()

    def task_done(task):
        tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("A realtime control operation failed")

    @session.on("close")
    def on_session_closed(event):
        ctx.shutdown()

    @ctx.room.on("data_received")
    def on_control(packet: rtc.DataPacket):
        if (
            packet.topic != "hireverse.control"
            or len(packet.data) > 4096
            or packet.participant is None
            or packet.participant.identity != identity
        ):
            return
        try:
            payload = json.loads(packet.data)
        except (ValueError, UnicodeDecodeError):
            return
        if isinstance(payload, dict) and payload.get("type") == "repeat_question":
            task = asyncio.create_task(interviewer.repeat_question())
            tasks.add(task)
            task.add_done_callback(task_done)

    @session.on("error")
    def on_voice_error(event):
        # SDK errors may contain provider request details; keep client messages generic.
        task = asyncio.create_task(
            emit(
                {
                    "type": "error",
                    "interview_id": str(interview_id),
                    "message": (
                        "Voice service failed. Check the worker console and provider credentials."
                    ),
                }
            )
        )
        tasks.add(task)
        task.add_done_callback(task_done)

    async def cleanup():
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await session.aclose()

    ctx.add_shutdown_callback(cleanup)
    await session.start(
        room=ctx.room,
        agent=interviewer,
        room_options=room_io.RoomOptions(participant_identity=identity),
        record=False,
    )


def main():
    if any(command in sys.argv for command in ("dev", "start", "console")):
        try:
            require_realtime_settings(settings)
        except ServiceError as error:
            raise SystemExit(error.message) from None
    agents.cli.run_app(server)


if __name__ == "__main__":
    main()
