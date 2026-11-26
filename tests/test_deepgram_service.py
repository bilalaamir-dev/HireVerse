import asyncio
import io
import json
import wave

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import DeepgramConfigurationError, DeepgramError, InvalidAudio
from app.services.deepgram_service import DeepgramAudioService


def wav_bytes(seconds=0.1):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x10" * int(16000 * seconds))
    return stream.getvalue()


def invoke(handler, operation, **config):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepgramAudioService(client, Settings(deepgram_api_key="test-key", **config))
            return await operation(service)

    return asyncio.run(run())


def test_deepgram_stt_sends_bounded_wav_and_recovers_transcript():
    def handler(request):
        assert str(request.url).startswith("https://api.deepgram.com/v1/listen?")
        assert request.headers["authorization"] == "Token test-key"
        assert request.headers["content-type"] == "audio/wav"
        assert request.url.params["model"] == "nova-3"
        assert request.url.params["smart_format"] == "true"
        with wave.open(io.BytesIO(request.content), "rb") as wav:
            assert wav.getframerate() == 16000
            assert wav.getnchannels() == 1
        return httpx.Response(
            200,
            json={
                "results": {
                    "channels": [
                        {"alternatives": [{"transcript": "  A database index speeds up reads.  "}]}
                    ]
                }
            },
        )

    transcript = invoke(handler, lambda service: service.transcribe(wav_bytes()))
    assert transcript == "A database index speeds up reads."


def test_deepgram_tts_returns_mp3_with_server_side_key():
    def handler(request):
        assert request.url.path == "/v1/speak"
        assert request.url.params["model"] == "aura-2-thalia-en"
        assert request.url.params["encoding"] == "mp3"
        assert request.url.params["bit_rate"] == "32000"
        assert json.loads(request.content) == {"text": "Welcome"}
        assert request.headers["authorization"] == "Token test-key"
        return httpx.Response(200, content=b"test-mp3", headers={"Content-Type": "audio/mpeg"})

    assert invoke(handler, lambda service: service.synthesize("Welcome")) == b"test-mp3"


@pytest.mark.parametrize("body", [{}, {"results": {"channels": []}}])
def test_malformed_deepgram_stt_response_is_sanitized(body):
    with pytest.raises(DeepgramError):
        invoke(
            lambda request: httpx.Response(200, json=body),
            lambda service: service.transcribe(wav_bytes()),
        )


def test_deepgram_empty_transcript_and_bad_audio_are_rejected():
    def handler(request):
        return httpx.Response(
            200, json={"results": {"channels": [{"alternatives": [{"transcript": ""}]}]}}
        )

    with pytest.raises(InvalidAudio):
        invoke(handler, lambda service: service.transcribe(wav_bytes()))
    with pytest.raises(InvalidAudio):
        invoke(handler, lambda service: service.transcribe(b"not audio"))


def test_deepgram_rejects_long_recording_before_sending_to_paid_service():
    def handler(request):
        raise AssertionError("Over-limit audio must not reach Deepgram")

    with pytest.raises(InvalidAudio):
        invoke(handler, lambda service: service.transcribe(wav_bytes(1.1)), max_audio_seconds=1)


@pytest.mark.parametrize("status", [401, 429, 503])
def test_deepgram_provider_failures_do_not_expose_response_body(status):
    def handler(request):
        return httpx.Response(status, json={"message": "private provider detail"})

    with pytest.raises(DeepgramError) as result:
        invoke(handler, lambda service: service.synthesize("Welcome"))
    assert "private provider detail" not in result.value.message


def test_deepgram_json_error_cannot_be_returned_as_mp3():
    with pytest.raises(DeepgramError):
        invoke(
            lambda request: httpx.Response(200, json={"error": "oops"}),
            lambda service: service.synthesize("Welcome"),
        )


def test_missing_deepgram_key_fails_before_network():
    async def run():
        async with httpx.AsyncClient() as client:
            service = DeepgramAudioService(client, Settings())
            with pytest.raises(DeepgramConfigurationError):
                await service.synthesize("Welcome")
            with pytest.raises(DeepgramConfigurationError):
                await service.transcribe(wav_bytes())

    asyncio.run(run())
