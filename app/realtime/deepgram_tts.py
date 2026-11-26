"""Buffered MP3 synthesis for complete interview questions on variable connections."""

import httpx
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    APIConnectionError,
    APIConnectOptions,
    APIError,
    APIStatusError,
    APITimeoutError,
    tts,
    utils,
)

from app.core.errors import DeepgramConfigurationError, DeepgramError
from app.services.deepgram_service import DeepgramAudioService


class BufferedDeepgramTTS(tts.TTS):
    def __init__(self, audio: DeepgramAudioService):
        # Deepgram's MP3 endpoint produces 22050 Hz audio. LiveKit decodes it to PCM
        # locally; unlike the default WebSocket plugin, no PCM crosses this cloud leg.
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False), sample_rate=22050, num_channels=1
        )
        self.audio = audio

    @property
    def model(self):
        return self.audio.settings.deepgram_tts_model

    @property
    def provider(self):
        return "Deepgram"

    def synthesize(
        self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS
    ):
        return BufferedSpeech(tts=self, input_text=text, conn_options=conn_options)


class BufferedSpeech(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter):
        try:
            audio = await self._tts.audio.synthesize(self.input_text)
        except DeepgramConfigurationError:
            raise APIError("Deepgram API key is missing", retryable=False) from None
        except DeepgramError as error:
            cause = error.__cause__
            if isinstance(cause, httpx.HTTPStatusError):
                raise APIStatusError(
                    message=error.message, status_code=cause.response.status_code
                ) from None
            if isinstance(cause, httpx.TimeoutException):
                raise APITimeoutError(error.message) from None
            raise APIConnectionError(error.message) from None
        # Buffer the sentence before exposing frames. A temporary network stall
        # adds a wait before speech instead of starving a question already playing.
        output_emitter.initialize(
            request_id=utils.shortuuid(),
            sample_rate=self._tts.sample_rate,
            num_channels=1,
            mime_type="audio/mpeg",
        )
        output_emitter.push(audio)
        output_emitter.flush()
