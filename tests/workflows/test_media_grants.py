"""Session-local access to shared immutable media."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from fruitfly_agent.core.data_model import MediaMetadata, ResourceMediaSource, VideoBlock
from fruitfly_agent.core.session import Session
from fruitfly_agent.run.storage.artifacts import DataArtifactStore
from fruitfly_agent.run.storage.media import SessionMedia


class MediaGrants(unittest.TestCase):
    def test_stage_cancel_commit_and_restore(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store = DataArtifactStore(root / "artifacts")
        session = self.enterContext(Session(root / "one.jsonl"))
        host = SessionMedia(store, session)
        data = bytes(2**20)
        source = ResourceMediaSource("sha256:" + hashlib.sha256(data).hexdigest())
        block = VideoBlock(source, "video/mp4", MediaMetadata(len(data)))
        with host.stage(block, data, "fixture") as cancelled:
            self.assertFalse(host.grants)
        with self.assertRaises(ValueError):
            cancelled()
        with host.stage(block, data, "fixture") as commit:
            self.assertEqual(commit(), commit())
        self.assertLess((root / "one.jsonl").stat().st_size, 4096)
        restored = SessionMedia(store, session)
        self.assertEqual(restored.resolve(block, limit=len(data)), data)
        with self.assertRaises(ValueError):
            restored.resolve(block, limit=1)
        other = SessionMedia(store, self.enterContext(Session(root / "two.jsonl")))
        with self.assertRaises(ValueError):
            other.resolve(block, limit=len(data))
        with self.assertRaises(ValueError):
            restored.resolve(VideoBlock(source, "video/webm", block.metadata), limit=len(data))
        unrelated = host.put(b"other", "application/octet-stream", "unrelated")
        with self.assertRaises(ValueError):
            host.accept_from(other, unrelated)
        other.accept_from(host, source.resource_id)
        self.assertEqual(other.resolve(block, limit=len(data)), data)
        with self.assertRaises(ValueError):
            other.read(unrelated)
        with store.open_binary(source.resource_id) as stream:
            artifact = Path(stream.name)
        artifact.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            restored.resolve(block, limit=len(data))
        with self.assertRaises(ValueError):
            SessionMedia(store, session)
