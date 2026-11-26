import asyncio
import threading

from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import AudioError, InvalidAudio
from app.services.audio_decoder import decode_waveform


class AudioService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._model = None
        self._whisper_lock = threading.Lock()

    async def transcribe(self, data: bytes) -> str:
        return await run_in_threadpool(self._transcribe, data)

    def _transcribe(self, data: bytes) -> str:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise AudioError() from exc

        waveform = decode_waveform(data, self.settings.max_audio_seconds)

        with self._whisper_lock:
            try:
                if self._model is None:
                    self._model = WhisperModel(
                        self.settings.whisper_model,
                        device=self.settings.whisper_device,
                        compute_type=self.settings.whisper_compute_type,
                    )
                segments, _ = self._model.transcribe(waveform, beam_size=1, vad_filter=True)
                text = " ".join(segment.text.strip() for segment in segments).strip()
            except Exception as exc:
                raise AudioError() from exc
        if not text:
            raise InvalidAudio()
        return text

    async def synthesize(self, text: str) -> bytes:
        try:
            import edge_tts

            async def collect() -> bytes:
                chunks = []
                communicate = edge_tts.Communicate(text, self.settings.tts_voice)
                async for event in communicate.stream():
                    if event["type"] == "audio":
                        chunks.append(event["data"])
                return b"".join(chunks)

            result = await asyncio.wait_for(collect(), timeout=60)
            if not result:
                raise AudioError()
            return result
        except AudioError:
            raise
        except Exception as exc:
            raise AudioError() from exc
