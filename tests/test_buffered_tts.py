import asyncio
import io

import httpx
import pytest

from app.core.config import Settings
from app.services.deepgram_service import DeepgramAudioService

agents = pytest.importorskip("livekit.agents")
module = pytest.importorskip("app.realtime.deepgram_tts")


def mp3_clip():
    import av
    import numpy as np

    target = io.BytesIO()
    with av.open(target, mode="w", format="mp3") as container:
        stream = container.add_stream("libmp3lame", rate=22050)
        stream.layout = "mono"
        frame = av.AudioFrame.from_ndarray(
            np.zeros((1, 4410), dtype=np.int16), format="s16", layout="mono"
        )
        frame.sample_rate = 22050
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return target.getvalue()


def test_partial_download_does_not_start_playback_and_complete_mp3_decodes_to_audio():
    async def run():
        clip = mp3_clip()
        received_first = asyncio.Event()
        finish_download = asyncio.Event()

        class SlowResponse(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield clip[: len(clip) // 2]
                received_first.set()
                await finish_download.wait()
                yield clip[len(clip) // 2 :]

        async def handler(request):
            return httpx.Response(
                200, stream=SlowResponse(), headers={"Content-Type": "audio/mpeg"}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = module.BufferedDeepgramTTS(
                DeepgramAudioService(client, Settings(deepgram_api_key="test-key"))
            )
            frames = []
            async with adapter.synthesize("Explain an index.") as stream:

                async def consume():
                    async for event in stream:
                        frames.append(event.frame)

                consuming = asyncio.create_task(consume())
                await asyncio.wait_for(received_first.wait(), timeout=5)
                assert not frames
                assert not consuming.done()
                finish_download.set()
                await asyncio.wait_for(consuming, timeout=10)
            assert sum(frame.duration for frame in frames) >= 0.19
            assert all(frame.sample_rate == 22050 and frame.num_channels == 1 for frame in frames)

    asyncio.run(run())


@pytest.mark.parametrize("status", [401, 429, 503])
def test_provider_failures_keep_status_without_leaking_response_or_key(status):
    async def run():
        def handler(request):
            return httpx.Response(status, json={"error": "private-provider-details"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = module.BufferedDeepgramTTS(
                DeepgramAudioService(client, Settings(deepgram_api_key="private-key"))
            )
            with pytest.raises(agents.APIStatusError) as error:
                async with adapter.synthesize(
                    "Test", conn_options=agents.APIConnectOptions(max_retry=0)
                ) as stream:
                    async for event in stream:
                        pass
            assert error.value.status_code == status
            assert "private-provider-details" not in str(error.value)
            assert "private-key" not in str(error.value)

    asyncio.run(run())
