import io

from app.core.errors import AudioError, InvalidAudio


def decode_waveform(data: bytes, max_seconds: int):
    """Bound decoding by actual sample count, independent of container metadata."""
    try:
        import av
        import numpy as np
    except ImportError as exc:
        raise AudioError() from exc
    try:
        chunks = []
        samples = 0
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        with av.open(io.BytesIO(data)) as container:
            for frame in container.decode(audio=0):
                for decoded in resampler.resample(frame):
                    samples += decoded.samples
                    if samples > max_seconds * 16000:
                        raise InvalidAudio()
                    chunks.append(decoded.to_ndarray().reshape(-1))
            for decoded in resampler.resample(None):
                samples += decoded.samples
                if samples > max_seconds * 16000:
                    raise InvalidAudio()
                chunks.append(decoded.to_ndarray().reshape(-1))
        if not chunks or not samples:
            raise InvalidAudio()
        return np.concatenate(chunks).astype(np.float32) / 32768.0
    except InvalidAudio:
        raise
    except Exception as exc:
        raise InvalidAudio() from exc


def normalize_wav(data: bytes, max_seconds: int) -> bytes:
    import wave

    waveform = decode_waveform(data, max_seconds)
    import numpy as np

    pcm = np.clip(waveform * 32768.0, -32768, 32767).astype("<i2").tobytes()
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(pcm)
    return output.getvalue()
