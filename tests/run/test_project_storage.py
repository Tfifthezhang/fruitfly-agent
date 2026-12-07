"""Project display changes retain identity and guard concurrent edits."""
from pathlib import Path
import tempfile
import unittest

from fruitfly_agent.run.storage.locations import ProjectIdentity, record_project
from fruitfly_agent.run.storage.projects import ProjectStore
from fruitfly_agent.run.adapters.projects import ProjectService


class ProjectStorageTests(unittest.TestCase):
    def test_rename_reset_and_conflict_preserve_project(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            identity = ProjectIdentity.local(root / "workspace")
            project = root / identity.identity
            record_project(project, identity)
            original = (project / "project.json").read_bytes()
            service = ProjectService(ProjectStore(root))
            entry, = service.entries()
            service.rename(entry.identity, "果蝇开发", entry.revision)
            changed, = ProjectService(ProjectStore(root)).entries()
            self.assertEqual(changed.name, "果蝇开发")
            with self.assertRaisesRegex(ValueError, "changed"):
                service.rename(entry.identity, "stale", entry.revision)
            service.rename(changed.identity, "", changed.revision)
            reset, = service.entries()
            self.assertEqual(reset.name, "workspace")
            self.assertEqual((project / "project.json").read_bytes(), original)

    def test_legacy_remote_entry_can_be_renamed_offline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / ("remote-" + "a" * 64)).mkdir()
            service = ProjectService(ProjectStore(root))
            entry, = service.entries()
            self.assertEqual(entry.kind, "remote")
            service.rename(entry.identity, "远端研究", entry.revision)
            self.assertEqual(service.entries()[0].name, "远端研究")
