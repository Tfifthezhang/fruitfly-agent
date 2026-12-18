"""Offline checks with the optional media extra and locally generated files."""
from pathlib import Path
import tempfile
import unittest

from fruitfly_agent.core.data_model.media import image_bytes, validate_image
from fruitfly_agent.core.tool_runtime import ToolCallContext
from fruitfly_agent.lab.environment import LocalEnv
from fruitfly_agent.lab.tools import create_read_tool


class DecoderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = LocalEnv(str(self.root))

    async def observe(self, path, *, vision=True, audio=False, **selection):
        tool = create_read_tool(vision=vision, audio=audio)
        result = await tool.execute(ToolCallContext("select", "read", dict(path=path, **selection), self.env))
        for block in result.content:
            if block.type == "image":
                self.assertEqual(validate_image(image_bytes(block)), "image/jpeg")
        return result.content

    async def test_m4a_interval_is_decoded_to_a_bounded_pcm_clip(self):
        import av
        import base64
        import io
        import wave
        with av.open(str(self.root / "demo.m4a"), mode="w", format="ipod") as container:
            stream = container.add_stream("aac", rate=16000)
            stream.codec_context.layout = "mono"
            frame = av.AudioFrame(format="s16", layout="mono", samples=16000)
            frame.sample_rate = 16000
            frame.planes[0].update(bytes(8000) + b"AB" * 4000 + bytes(16000))
            for packet in stream.encode(frame):
                container.mux(packet)
            for packet in stream.encode(None):
                container.mux(packet)
        for enabled in (False, True):
            blocks = await self.observe("demo.m4a", audio=enabled, vision=False, start=0.25, end=0.5)
            if not enabled:
                self.assertTrue(all(b.type == "text" for b in blocks))
                continue
            self.assertEqual(blocks[-1].type, "audio")
            with wave.open(io.BytesIO(base64.b64decode(blocks[-1].data)), "rb") as clip:
                self.assertEqual((clip.getnframes(), clip.getframerate()), (4000, 16000))
                self.assertTrue(any(clip.readframes(4000)))

    async def test_gif_samples_and_crop(self):
        from PIL import Image
        images = [Image.new("RGB", (16, 16), color) for color in ("red", "blue", "green")]
        images[0].save(self.root / "demo.gif", save_all=True, append_images=images[1:],
                       duration=[100, 200, 100], loop=0)
        blocks = await self.observe("demo.gif", start=0, end=0.4, fps=10)
        self.assertEqual(sum(b.type == "image" for b in blocks), 3)
        self.assertIn("0.300000 s", " ".join(b.text for b in blocks if b.type == "text"))
        crop = await self.observe("demo.gif", region=[1, 1, 10, 10])
        self.assertEqual(crop[-1].type, "image")
        with self.assertRaisesRegex(ValueError, "outside"):
            await self.observe("demo.gif", region=[0, 0, 32, 32])

    async def test_document_is_opaque_and_pages_are_rejected(self):
        validate = create_read_tool().validate_arguments
        (self.root / "demo.pdf").write_bytes(b"%PDF-1.7\x00")
        for pages in ([1], [2, 1], [3]):
            self.assertFalse(validate(dict(path="demo.pdf", pages=pages)).is_ok)
        blocks = await self.observe("demo.pdf", view="metadata")
        self.assertIn("application/octet-stream", blocks[0].text)
