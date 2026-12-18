"""Decode actual Chat payloads without network access."""
import base64
from dataclasses import replace
import io
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

from fruitfly_agent.core.data_model import (
    AudioBlock, InlineMediaSource, MediaCapabilities, MediaMetadata, UserMessage, VideoBlock,
)
from fruitfly_agent.providers.chat_completions import ChatCompletionsProvider
from tests.support.provider_streams import SDKStream, view


from tests.support.recordings import recording


class NativeMedia(unittest.IsolatedAsyncioTestCase):
    async def test_complete_containers_in_chat(self):
        import av
        audio, video = recording(False), recording(True)
        parts = [cls(InlineMediaSource(base64.b64encode(raw).decode()), mime, MediaMetadata(len(raw)))
                 for cls, raw, mime in ((AudioBlock, audio, "audio/mp4"), (VideoBlock, video, "video/mp4"))]
        create = AsyncMock(return_value=SDKStream([NS(choices=[NS(index=0, finish_reason="stop", delta=NS(content="ok"))])]))
        caps = MediaCapabilities(["text", "audio", "video"], audio_types=["audio/mp4"], video_types=["video/mp4"])
        with patch("openai.AsyncOpenAI", return_value=NS(chat=NS(completions=NS(create=create)))):
            provider = ChatCompletionsProvider(api_key="offline", model="fixture", media_capabilities=caps, audio_data_url=True)
        await provider(replace(view(), messages=[UserMessage(parts)])).result()
        first, second = create.call_args.kwargs["messages"][-1]["content"]
        for url, raw in ((first["input_audio"]["data"], audio), (second["video_url"]["url"], video)):
            payload = base64.b64decode(url.split(",")[1], validate=True)
            self.assertEqual(payload, raw)
            with av.open(io.BytesIO(payload)) as source:
                self.assertTrue(any(any(bytes(f.planes[0])) for f in source.decode(audio=0)))
        with av.open(io.BytesIO(payload)) as source:
            self.assertEqual(len({bytes(f.planes[0])[0] for f in source.decode(video=0)}), 2)
