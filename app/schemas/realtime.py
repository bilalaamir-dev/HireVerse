from uuid import UUID

from pydantic import Field

from app.schemas.interview import StrictModel


class LiveKitConnection(StrictModel):
    interview_id: UUID
    server_url: str
    room_name: str
    participant_identity: str
    participant_token: str = Field(repr=False)
    expires_in_seconds: int


class RealtimeStatus(StrictModel):
    livekit_configured: bool
    deepgram_configured: bool
    rest_audio_provider: str
    realtime_speech_provider: str = "deepgram"
    agent_name: str
