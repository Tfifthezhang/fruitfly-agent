"""Real decoder and MCP projections with no server or model access."""
import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import wave

from fruitfly_agent.core.data_model import MediaCapabilities
from fruitfly_agent.core.tool_runtime import ToolCallContext
from fruitfly_agent.lab.environment import LocalEnv
from fruitfly_agent.lab.mcp.results import ResultStore
from fruitfly_agent.lab.tools import create_read_tool


def pcm():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", ""))
        audio.writeframes(b"AB"*16000)
    return buffer.getvalue()


class MediaObservations(unittest.IsolatedAsyncioTestCase):
    async def test_native_wav_and_rejected_fps(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        raw = pcm()
        (root / "file").write_bytes(raw)
        caps = MediaCapabilities(["text", "audio"], audio_types=["audio/wav"])
        tool = create_read_tool(media_capabilities=caps)
        for view in ("auto", "native"):
            result = await tool.execute(ToolCallContext("t", "read", dict(path="file", view=view), LocalEnv(str(root))))
            self.assertTrue(result.details["complete"])
            self.assertEqual(base64.b64decode(result.content[-1].data), raw)
        with self.assertRaises(ValueError):
            await tool.execute(ToolCallContext("t", "read", dict(path="file", start=0, end=1, fps=2), LocalEnv(str(root))))

    def test_mcp_wav_and_opaque_extension(self):
        records = []
        def retain(text):
            records.append(text)
            return "fixture"
        store = ResultStore(SimpleNamespace(name="test", max_result_bytes=100000, inline_result_chars=1024),
                            retain, lambda _: records[0])
        raw = base64.b64encode(pcm()).decode()
        reply = {"content": [{"type": "audio", "mimeType": "audio/wav", "data": raw},
                             {"type": "video", "data": "not-an-automatic-attachment"}]}
        result = store.convert(reply)
        self.assertEqual(json.loads(records[0]), reply)
        self.assertEqual(result.content[-1].data, raw)
        self.assertIn("retained", result.content[0].text)
        self.assertNotIn(raw, repr(result))
