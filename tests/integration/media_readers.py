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

    async def observe(self, path, *, vision=True, **selection):
        tool = create_read_tool(vision=vision)
        result = await tool.execute(ToolCallContext("select", "read", dict(path=path, **selection), self.env))
        for block in result.content:
            if block.type == "image":
                self.assertEqual(validate_image(image_bytes(block)), "image/jpeg")
        return result.content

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

    async def test_pdf_page_order_and_text_only_fallback(self):
        import pypdfium2 as pdf
        document = pdf.PdfDocument.new()
        try:
            for _ in range(2):
                document.new_page(100, 100).close()
            document.save(self.root / "demo.pdf")
        finally:
            document.close()
        pages = await self.observe("demo.pdf", pages=[2, 1])
        self.assertEqual([b.text for b in pages[1:] if b.type == "text"],
                         ["Page 2 of 2", "Page 1 of 2"])
        self.assertEqual(sum(b.type == "image" for b in pages), 2)
        text = await self.observe("demo.pdf", pages=[2], vision=False)
        self.assertTrue(all(block.type == "text" for block in text))
        with self.assertRaisesRegex(ValueError, "page exceeds"):
            await self.observe("demo.pdf", pages=[3])
