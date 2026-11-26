import asyncio
import json
from types import SimpleNamespace
from uuid import UUID

import pytest
from conftest import FakeAI, FakeAudio, MemoryRepository
from fastapi.testclient import TestClient
from test_interviews import answer, start

from app.core.config import Settings
from app.core.errors import RealtimeError
from app.main import create_app
from app.services.deepgram_service import DeepgramAudioService
from app.services.livekit_service import LiveKitGateway, candidate_identity, room_name


class Gateway:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def ensure_room_and_agent(self, interview_id):
        self.calls.append(interview_id)
        if self.fail:
            raise RealtimeError()


def configured(**kwargs):
    return Settings(
        livekit_url="wss://test.livekit.cloud",
        livekit_api_key="test-api-key",
        livekit_api_secret="test-secret-at-least-32-characters-long",
        deepgram_api_key="test-deepgram-key",
        **kwargs,
    )


def test_room_token_is_signed_scoped_and_never_contains_provider_secrets():
    jwt = pytest.importorskip("jwt")
    gateway = Gateway()
    settings = configured()
    with TestClient(
        create_app(settings, MemoryRepository(), FakeAI(), FakeAudio(), gateway)
    ) as client:
        session = start(client)
        response = client.post(f"/api/interviews/{session['id']}/livekit-token")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        connection = response.json()
        payload = jwt.decode(
            connection["participant_token"],
            settings.livekit_api_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer="test-api-key",
        )
        identifier = UUID(session["id"])
        assert gateway.calls == [identifier]
        assert payload["sub"] == candidate_identity(identifier)
        assert connection["room_name"] == room_name(identifier)
        assert payload["exp"] - payload["nbf"] == 600
        grants = payload["video"]
        assert grants["room"] == connection["room_name"]
        assert grants["roomJoin"] is True
        assert grants["canPublishSources"] == ["microphone"]
        assert grants.get("roomAdmin") is not True
        assert grants.get("agent") is not True
        for secret in ("test-deepgram-key", settings.livekit_api_secret.get_secret_value()):
            assert secret not in response.text
            assert secret not in json.dumps(payload)


def test_missing_config_status_and_test_client_page(backend):
    client, *_ = backend
    status = client.get("/api/realtime/status")
    assert status.status_code == 200
    assert not status.json()["livekit_configured"]
    assert not status.json()["deepgram_configured"]
    assert status.json()["rest_audio_provider"] == "local"
    assert status.json()["realtime_speech_provider"] == "deepgram"
    session = start(client)
    assert client.post(f"/api/interviews/{session['id']}/livekit-token").status_code == 503
    assert client.get("/voice").status_code == 200
    assert client.get("/voice-assets/voice.mjs").status_code == 200
    assert client.get("/voice-assets/voice.css").status_code == 200


def test_completed_interview_and_cloud_failure_do_not_issue_token():
    pytest.importorskip("livekit.api")
    gateway = Gateway(fail=True)
    with TestClient(
        create_app(configured(), MemoryRepository(), FakeAI(), FakeAudio(), gateway)
    ) as client:
        session = start(client, total_questions=1)
        url = f"/api/interviews/{session['id']}/livekit-token"
        assert client.post(url).status_code == 502
        answer(client, session)
        assert client.post(url).status_code == 409
        assert len(gateway.calls) == 1


def test_deepgram_can_be_selected_for_existing_rest_routes():
    with TestClient(
        create_app(configured(audio_provider="deepgram"), MemoryRepository(), FakeAI())
    ) as client:
        assert isinstance(client.app.state.audio, DeepgramAudioService)


@pytest.mark.parametrize("existing", ["none", "waiting", "running", "finished", "other", "deleted"])
def test_dispatch_reuses_active_jobs_and_replaces_finished_jobs(monkeypatch, existing):
    api = pytest.importorskip("livekit.api")
    calls = []
    identifier = UUID("12345678-1234-1234-1234-123456789012")

    async def create_room(request):
        assert request.name == room_name(identifier)
        assert request.max_participants == 2

    async def list_dispatch(name):
        assert name == room_name(identifier)
        if existing == "none":
            return []
        jobs = (
            []
            if existing == "waiting"
            else [
                SimpleNamespace(
                    state=SimpleNamespace(
                        status=api.JobStatus.JS_RUNNING
                        if existing == "running"
                        else api.JobStatus.JS_SUCCESS
                    )
                )
            ]
        )
        return [
            SimpleNamespace(
                agent_name="other" if existing == "other" else "hireverse-interviewer",
                state=SimpleNamespace(jobs=jobs, deleted_at=1 if existing == "deleted" else 0),
            )
        ]

    async def dispatch(request):
        calls.append(request)
        metadata = json.loads(request.metadata)
        assert metadata["participant_identity"] == candidate_identity(identifier)
        assert metadata["interview_id"] == str(identifier)

    class Client:
        def __init__(self, **kwargs):
            self.room = SimpleNamespace(create_room=create_room)
            self.agent_dispatch = SimpleNamespace(
                list_dispatch=list_dispatch, create_dispatch=dispatch
            )

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(api, "LiveKitAPI", Client)
    asyncio.run(LiveKitGateway(configured()).ensure_room_and_agent(identifier))
    assert len(calls) == (0 if existing in ("waiting", "running") else 1)
