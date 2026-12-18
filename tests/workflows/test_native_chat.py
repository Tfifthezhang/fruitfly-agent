"""Registered read, real Session and Chat adapter with an offline SDK stream."""
import base64
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

from fruitfly_agent.interactive import AgentApplication
from fruitfly_agent.run import RunApplicationFactory
from tests.support.media import write_models
from tests.support.provider_streams import SDKStream
from tests.support.recordings import recording


def call(identity, name, **args):
    part = NS(index=0, id=identity, function=NS(name=name, arguments=json.dumps(args)))
    return SDKStream([NS(choices=[NS(index=0, finish_reason="tool_calls", delta=NS(tool_calls=[part]))])])


def answer():
    return SDKStream([NS(choices=[NS(index=0, finish_reason="stop", delta=NS(content="done"))])])


class NativeChat(unittest.IsolatedAsyncioTestCase):
    async def test_recordings(self):
        for video in (False, True):
            with self.subTest(video=video):
                await self.exercise(video)

    async def exercise(self, video):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write_models(root, vision=False)
        path = root / ".fruitfly/models.yaml"
        kind, encoding = ("video", "video_url") if video else ("audio", "data_url")
        path.write_text(path.read_text().replace("[text]", f"[text, {kind}]")
                        + f"    media:\n      {kind}:\n        encoding: {encoding}\n")
        name = "meeting.mp4" if video else "meeting.m4a"
        raw = recording(video)
        (root / name).write_bytes(raw)
        create = AsyncMock(side_effect=[call("a", "read", path=name),
            call("b", "write", path="meeting.txt", content="fixture"), answer(), answer()])
        with patch("openai.AsyncOpenAI", return_value=NS(chat=NS(completions=NS(create=create)), close=AsyncMock())):
            app = AgentApplication(RunApplicationFactory(cwd=root, user_root=root / "user",
                environment={"TEST_KEY": "offline"}))
            await app.start()
            try:
                session = Path(app.status.session_path)
                result = await app.submit("read and write")
                self.assertFalse(result.is_error, result.error_details)
                self.assertEqual((root / "meeting.txt").read_text(), "fixture")
            finally:
                await app.close()
            self.assertNotIn(base64.b64encode(raw), session.read_bytes())
            reference = next(
                json.loads(b.text)["read_path"] for message in result.canonical_messages
                if message.role == "toolResult" and message.tool_call_id == "a"
                for b in message.content if b.type == "text" and "read_path" in b.text)
            create.side_effect = [call("reread", "read", path=reference), answer()]
            (root / name).write_bytes(b"changed")
            await app.start(resume=True, session_path=session)
            try:
                result = await app.submit("continue")
                self.assertFalse(result.is_error, result.error_details)
            finally:
                await app.close()
        for request in (create.call_args_list[1], create.call_args_list[-1]):
            part = next(b for m in request.kwargs["messages"] if isinstance(m["content"], list)
                        for b in m["content"] if b["type"] in ("input_audio", "video_url"))
            url = part["video_url"]["url"] if video else part["input_audio"]["data"]
            self.assertEqual(base64.b64decode(url.split(",")[1], validate=True), raw)

    async def test_frozen_mixed_attachments_and_cli_order(self):
        from fruitfly_agent.run.cli import create_parser
        from fruitfly_agent.interactive.terminal.features.composer import Composer
        from tests.support.media import png_bytes

        args = create_parser().parse_args(["--attach", "a.m4a", "--image", "i.png", "--attach", "v.mp4"])
        self.assertEqual(args.attachments, [("--attach", "a.m4a"), ("--image", "i.png"), ("--attach", "v.mp4")])
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write_models(root)
        path = root / ".fruitfly/models.yaml"
        path.write_text(path.read_text().replace("[text, image]", "[text, image, audio, video]")
                        + "    media:\n      audio: {encoding: data_url}\n      video: {encoding: video_url}\n")
        raw = recording(False)
        (root / "a file.m4a").write_bytes(raw)
        (root / "v.mp4").write_bytes(recording(True))
        (root / "i.png").write_bytes(png_bytes())
        create = AsyncMock(return_value=answer())
        with patch("openai.AsyncOpenAI", return_value=NS(chat=NS(completions=NS(create=create)), close=AsyncMock())):
            app = AgentApplication(RunApplicationFactory(cwd=root, user_root=root / "user",
                environment={"TEST_KEY": "offline"}))
            await app.start()
            try:
                composer = Composer(app.load_attachment)
                text = '@"a file.m4a" @i.png @v.mp4'
                draft, _ = composer.transform(text, len(text))
                (root / "a file.m4a").write_bytes(b"changed")
                result = await app.submit(composer.prepare(draft))
                self.assertFalse(result.is_error, result.error_details)
                parts = [b for b in create.call_args.kwargs["messages"][-1]["content"] if b["type"] != "text"]
                self.assertEqual([b["type"] for b in parts], ["input_audio", "image_url", "video_url"])
                self.assertEqual(base64.b64decode(parts[0]["input_audio"]["data"].split(",")[1]), raw)
            finally:
                await app.close()

    async def test_clip_fallback_and_archive(self):
        import io
        import av
        from fruitfly_agent.core.data_model import (AssistantMessage, ContextItem, MediaCapabilities,
            ToolCallBlock, ToolResultMessage, UserMessage)
        from fruitfly_agent.core.session import Session
        from fruitfly_agent.core.tool_runtime import ToolCallContext
        from fruitfly_agent.lab.context_manager.reduction.methods.layered_compaction.projection import shrink_results
        from fruitfly_agent.lab.environment import LocalEnv
        from fruitfly_agent.lab.tools import create_read_tool
        from fruitfly_agent.lab.tools.resources import ResourceRegistry
        from fruitfly_agent.lab.tools.media_resources import MediaResourceView
        from fruitfly_agent.run.storage.artifacts import DataArtifactStore
        from fruitfly_agent.run.storage.media import SessionMedia

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "demo.mp4").write_bytes(recording(True))
        session = self.enterContext(Session(root / "session.jsonl"))
        host = SessionMedia(DataArtifactStore(root / "artifacts"), session)
        registry = ResourceRegistry()
        self.addCleanup(registry.close)
        media = MediaResourceView(registry, host.read, host.put, host)
        video = MediaCapabilities(["text", "video"], video_types=["video/mp4"])
        fallback = MediaCapabilities(["text", "image", "audio"], image_types=["image/jpeg"], audio_types=["audio/wav"])

        async def read(caps, path="demo.mp4", **kwargs):
            tool = create_read_tool(host.put, media=media, resources=registry, media_capabilities=caps)
            return await tool.execute(ToolCallContext("a", "read", dict(path=path, **kwargs), LocalEnv(str(root))))

        preview = await read(fallback)
        self.assertEqual(set(preview.details["supplied_modalities"]), {"image", "audio"})
        clip = await read(video, view="native", start=0.5, end=1)
        raw = host.resolve(clip.content[-1], limit=2**20)
        for kind in ("audio", "video"):
            with av.open(io.BytesIO(raw)) as source:
                self.assertAlmostEqual(source.duration/1e6, 0.5, places=2)
                self.assertIsNotNone(next(source.decode(**{kind: 0})))
        message = ToolResultMessage("a", clip.content)
        original = (AssistantMessage([ToolCallBlock("a", "read", {})]), message, UserMessage("later"))
        items = [ContextItem(str(i), m) for i, m in enumerate(original)]
        projected = shrink_results(original, items, "history/", NS(keep_recent_groups=1))
        self.assertEqual([b.type for b in projected[1].content], ["text", "text"])
        self.assertIn(clip.details["read_path"], projected[1].text)
        again = await read(video, clip.details["read_path"])
        self.assertEqual(again.content[-1], message.content[-1])
