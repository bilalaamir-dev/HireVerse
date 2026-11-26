import asyncio
import io
import math
import struct
import wave
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import InvalidAudio
from app.services.audio_service import AudioService

pytest.importorskip("av")
pytest.importorskip("faster_whisper")


def recording(seconds=0.1, rate=44100, channels=2):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = [
            struct.pack("<h", int(10000 * math.sin(2 * math.pi * 440 * i / rate))) * channels
            for i in range(int(rate * seconds))
        ]
        wav.writeframes(b"".join(frames))
    return output.getvalue()


class WhisperDouble:
    def __init__(self):
        self.waveform = None

    def transcribe(self, waveform, **kwargs):
        self.waveform = waveform
        return iter([SimpleNamespace(text=" decoded audio ")]), None


def test_real_wav_decoder_resamples_stereo_to_16khz_mono_without_loading_model():
    service = AudioService(Settings())
    model = WhisperDouble()
    service._model = model
    text = asyncio.run(service.transcribe(recording()))
    assert text == "decoded audio"
    assert model.waveform.ndim == 1
    assert model.waveform.dtype.name == "float32"
    assert 1590 <= model.waveform.size <= 1610
    assert 0 < abs(model.waveform).max() < 1


def test_decoded_duration_is_enforced_before_inference():
    service = AudioService(Settings(max_audio_seconds=1))
    model = WhisperDouble()
    service._model = model
    with pytest.raises(InvalidAudio):
        asyncio.run(service.transcribe(recording(seconds=1.1)))
    assert model.waveform is None


def test_malformed_audio_is_rejected_before_inference():
    service = AudioService(Settings())
    model = WhisperDouble()
    service._model = model
    with pytest.raises(InvalidAudio):
        asyncio.run(service.transcribe(b"this is not an audio container"))
    assert model.waveform is None
