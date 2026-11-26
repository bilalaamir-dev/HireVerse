import httpx
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import DeepgramConfigurationError, DeepgramError, InvalidAudio
from app.services.audio_decoder import normalize_wav


class DeepgramAudioService:
    """Deepgram REST adapters for the existing upload and MP3 endpoints.

    The LiveKit worker uses the streaming Deepgram plugins instead of these batch calls.
    """

    def __init__(self, client: httpx.AsyncClient, settings: Settings):
        self.client = client
        self.settings = settings

    def _headers(self, content_type: str) -> dict[str, str]:
        key = self.settings.deepgram_api_key.get_secret_value()
        if not key:
            raise DeepgramConfigurationError()
        return {"Authorization": f"Token {key}", "Content-Type": content_type}

    async def transcribe(self, data: bytes) -> str:
        headers = self._headers("audio/wav")
        if len(data) > self.settings.max_audio_mb * 1024 * 1024:
            raise InvalidAudio()
        # Normalize MP3/WAV/WebM to a bounded, self-describing WAV before sending it.
        wav = await run_in_threadpool(normalize_wav, data, self.settings.max_audio_seconds)
        try:
            response = await self.client.post(
                "https://api.deepgram.com/v1/listen",
                headers=headers,
                params={
                    "model": self.settings.deepgram_stt_model,
                    "language": self.settings.deepgram_language,
                    "smart_format": "true",
                },
                content=wav,
                timeout=self.settings.deepgram_timeout_seconds,
            )
            response.raise_for_status()
            transcript = response.json()["results"]["channels"][0]["alternatives"][0][
                "transcript"
            ].strip()
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            AttributeError,
        ) as exc:
            raise DeepgramError() from exc
        if not transcript:
            raise InvalidAudio()
        return transcript

    async def synthesize(self, text: str) -> bytes:
        try:
            response = await self.client.post(
                "https://api.deepgram.com/v1/speak",
                headers=self._headers("application/json"),
                params={
                    "model": self.settings.deepgram_tts_model,
                    "encoding": "mp3",
                    "bit_rate": 32000,
                },
                json={"text": text},
                timeout=self.settings.deepgram_timeout_seconds,
            )
            response.raise_for_status()
            if not response.content or not response.headers.get("content-type", "").startswith(
                "audio/"
            ):
                raise DeepgramError()
            return response.content
        except httpx.HTTPError as exc:
            raise DeepgramError() from exc
