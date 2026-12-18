"""Session record contracts independent of codecs and storage."""
import unittest

from fruitfly_agent.core.data_model import (
    AudioBlock, ImageBlock, InlineMediaSource, MediaCapabilities, MediaMetadata,
    ResourceMediaSource, TextBlock, ToolResultMessage, UserMessage, VideoBlock,
    block_from_dict, message_from_dict,
)


class MixedRecords(unittest.TestCase):
    def test_both_sources_and_roles(self):
        parts = [TextBlock("observe")]
        for source in (InlineMediaSource("YWJj"), ResourceMediaSource("sha256:" + "a"*64)):
            for cls, mime in ((AudioBlock, "audio/mp4"), (ImageBlock, "image/png"), (VideoBlock, "video/mp4")):
                parts.append(cls(source=source, media_type=mime, metadata=MediaMetadata(3)))
        for message in (UserMessage(parts), ToolResultMessage("read", parts)):
            self.assertEqual(message_from_dict(message.to_dict()), message)
            self.assertNotIn("YWJj", repr(message))
        self.assertEqual(ToolResultMessage("read", parts).text, "observe")
        with self.assertRaises(ValueError):
            message_from_dict({"role": "assistant", "content": [parts[-1].to_dict()]})

    def test_legacy_image(self):
        old = {"type": "image", "media_type": "image/png", "data": "YWJj"}
        self.assertEqual(block_from_dict(old).to_dict(), old)

    def test_corrupt_record(self):
        record = VideoBlock(InlineMediaSource("YWJj"), "video/mp4", MediaMetadata(3)).to_dict()
        for override in (dict(media_type="audio/mp4"), dict(data="YWJj"), dict(source={}),
                         dict(source=dict(kind="inline", data="!")), dict(metadata=dict(size_bytes=True)),
                         dict(metadata=dict(size_bytes=4)), dict(metadata=dict(size_bytes=3, width=0)),
                         dict(metadata=dict(size_bytes=3, duration_seconds=float("nan"))),
                         dict(source=dict(kind="resource", resource_id="sha256:bad"))):
            with self.subTest(override=override), self.assertRaises(ValueError):
                block_from_dict(record | override)

    def test_modalities(self):
        caps = MediaCapabilities(["text", "audio"], audio_types=["audio/mp4"])
        self.assertTrue(caps.accepts("audio/mp4"))
        self.assertFalse(caps.supports("image"))
        for kinds in (["audio"], ["text", "text"], ["text", "unknown"]):
            with self.assertRaises(ValueError):
                MediaCapabilities(kinds)
