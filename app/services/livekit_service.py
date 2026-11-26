import asyncio
import json
import weakref
from datetime import timedelta
from uuid import UUID

from app.core.config import Settings
from app.core.errors import InvalidTransition, RealtimeConfigurationError, RealtimeError
from app.schemas.realtime import LiveKitConnection, RealtimeStatus
from app.services.interview_service import InterviewService


def room_name(interview_id: UUID) -> str:
    return f"hireverse-{interview_id}"


def candidate_identity(interview_id: UUID) -> str:
    return f"candidate-{interview_id}"


def require_realtime_settings(settings: Settings) -> None:
    if not (
        settings.livekit_url
        and settings.livekit_api_key.get_secret_value()
        and settings.livekit_api_secret.get_secret_value()
        and settings.deepgram_api_key.get_secret_value()
    ):
        raise RealtimeConfigurationError()


def livekit_sdk():
    try:
        from livekit import api
    except ImportError as exc:
        raise RealtimeConfigurationError() from exc
    return api


class LiveKitGateway:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def ensure_room_and_agent(self, interview_id: UUID) -> None:
        api = livekit_sdk()
        name = room_name(interview_id)
        try:
            async with api.LiveKitAPI(
                url=self.settings.livekit_url,
                api_key=self.settings.livekit_api_key.get_secret_value(),
                api_secret=self.settings.livekit_api_secret.get_secret_value(),
            ) as client:
                # CreateRoom returns the existing room when it has already been created.
                await client.room.create_room(
                    api.CreateRoomRequest(name=name, empty_timeout=300, max_participants=2)
                )
                dispatches = await client.agent_dispatch.list_dispatch(name)
                for dispatch in dispatches:
                    if dispatch.agent_name != self.settings.livekit_agent_name:
                        continue
                    state = dispatch.state
                    if state.deleted_at:
                        continue
                    # Empty jobs means a dispatch is waiting for its worker.
                    if not state.jobs or any(
                        job.state.status in (api.JobStatus.JS_PENDING, api.JobStatus.JS_RUNNING)
                        for job in state.jobs
                    ):
                        return
                await client.agent_dispatch.create_dispatch(
                    api.CreateAgentDispatchRequest(
                        agent_name=self.settings.livekit_agent_name,
                        room=name,
                        metadata=json.dumps(
                            {
                                "interview_id": str(interview_id),
                                "participant_identity": candidate_identity(interview_id),
                            }
                        ),
                    )
                )
        except Exception as exc:
            raise RealtimeError() from exc


class LiveKitService:
    def __init__(self, settings: Settings, interviews: InterviewService, gateway=None):
        self.settings = settings
        self.interviews = interviews
        self.gateway = gateway if gateway is not None else LiveKitGateway(settings)
        self._locks: weakref.WeakValueDictionary[UUID, asyncio.Lock] = weakref.WeakValueDictionary()

    def status(self) -> RealtimeStatus:
        return RealtimeStatus(
            livekit_configured=bool(
                self.settings.livekit_url
                and self.settings.livekit_api_key.get_secret_value()
                and self.settings.livekit_api_secret.get_secret_value()
            ),
            deepgram_configured=bool(self.settings.deepgram_api_key.get_secret_value()),
            rest_audio_provider=self.settings.audio_provider,
            agent_name=self.settings.livekit_agent_name,
        )

    async def connect(self, interview_id: UUID) -> LiveKitConnection:
        session = await self.interviews.get(interview_id)
        if session.status != "active" or session.current_question is None:
            raise InvalidTransition()
        require_realtime_settings(self.settings)
        api = livekit_sdk()
        # Collapse repeated button presses in the development API process.
        lock = self._locks.setdefault(interview_id, asyncio.Lock())
        async with lock:
            await self.gateway.ensure_room_and_agent(interview_id)
        token = (
            api.AccessToken(
                self.settings.livekit_api_key.get_secret_value(),
                self.settings.livekit_api_secret.get_secret_value(),
            )
            .with_identity(candidate_identity(interview_id))
            .with_name("Interview candidate")
            .with_ttl(timedelta(seconds=self.settings.livekit_token_ttl_seconds))
            .with_grants(
                api.VideoGrants(
                    room_join=True,
                    room=room_name(interview_id),
                    can_publish=True,
                    can_publish_sources=["microphone"],
                    can_subscribe=True,
                    can_publish_data=True,
                )
            )
            .to_jwt()
        )
        return LiveKitConnection(
            interview_id=interview_id,
            server_url=self.settings.livekit_url,
            room_name=room_name(interview_id),
            participant_identity=candidate_identity(interview_id),
            participant_token=token,
            expires_in_seconds=self.settings.livekit_token_ttl_seconds,
        )
