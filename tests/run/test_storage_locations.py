"""Host locations isolate project identity from configuration and Session names."""
from pathlib import Path
import tempfile
import unittest
from fruitfly_agent.run.storage.locations import ProjectIdentity, SessionLocations
from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths


class StorageLocationsTest(unittest.TestCase):
    def test_projects_share_configuration_and_isolate_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            personal = root / 'personal'
            first = DailyConfigurationPaths.resolve(root / 'first', None, personal_root=personal)
            second = DailyConfigurationPaths.resolve(root / 'second', None, personal_root=personal)
            self.assertEqual(first.config, second.config)
            self.assertNotEqual(first.workspace_state, second.workspace_state)
            self.assertEqual(first.workspace_state.name, ProjectIdentity.local(root / 'first').identity)
            self.assertTrue(first.workspace_state.is_relative_to(personal / 'projects'))

    def test_child_locations_cannot_escape_the_parent(self):
        location = SessionLocations(Path('/project/sessions/one/session.jsonl'))
        self.assertEqual(Path('/project/sessions/one/subagents/child/session.jsonl'), location.child('child').transcript)
        self.assertEqual(Path('/project/sessions/one/operations'), location.operations)
        for identity in ('..', '.', '../escape', ''):
            with self.subTest(identity=identity), self.assertRaises(ValueError):
                location.child(identity)

    def test_migration_previews_then_copies_without_changing_source(self):
        from fruitfly_agent.core.session import Session
        from fruitfly_agent.core.data_model import UserMessage
        from fruitfly_agent.run.storage.workspace_migration import migrate_project
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            project, personal = root / 'project', root / 'personal'
            path = project / '.fruitfly/sessions/old.jsonl'
            with Session(path) as session:
                session.append('message', {'message': UserMessage('Original input').to_dict()})
            before = path.read_bytes()
            preview = migrate_project(project, personal)
            self.assertEqual('preview', preview['status'])
            self.assertFalse(personal.exists())
            copied = migrate_project(project, personal, apply=True)
            destination = Path(copied['destination']) / 'sessions/old/session.jsonl'
            self.assertEqual(before, destination.read_bytes())
            self.assertEqual(before, path.read_bytes())
            migrate_project(project, personal, apply=True)
            destination.write_bytes(b'conflict')
            with self.assertRaisesRegex(ValueError, 'conflicts'):
                migrate_project(project, personal, apply=True)

    def test_frozen_resource_changes_reject_before_runtime_construction(self):
        import hashlib
        import json
        from fruitfly_agent.run.configuration.bundle import validate_system_bundle
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            configuration = root / 'config.yaml'
            configuration.write_text('frozen fixture')
            resource = root / 'resource.txt'
            resource.write_text('original')
            (root / 'snapshot.json').write_text(json.dumps({
                'schema_version': 1,
                'config_sha256': hashlib.sha256(configuration.read_bytes()).hexdigest(),
                'resources': [{'path': 'resource.txt', 'sha256': hashlib.sha256(resource.read_bytes()).hexdigest()}],
            }))
            self.assertEqual(configuration, validate_system_bundle(root))
            resource.write_text('changed')
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                validate_system_bundle(root)

    def test_migration_materializes_owner_content_and_keeps_immutable_dependencies(self):
        from fruitfly_agent.run.storage.workspace_migration import migrate_project
        from fruitfly_agent.run.storage.artifacts import DataArtifactStore
        from fruitfly_agent.run.storage.retained_state import RetainedStateStore
        from fruitfly_agent.lab.context_manager.augmentation.skills.library import builtin_entries
        from fruitfly_agent.improvement.contracts.versions import canonical_json
        from tests.support.retained import memory
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            project, personal = root / 'project', root / 'personal'
            artifacts = DataArtifactStore(project / '.fruitfly/artifacts')
            documents = {'skill-library': [builtin_entries()[0]], 'memory-library': [memory()]}
            for key, entries in documents.items():
                content = artifacts.put_text(canonical_json(entries)).artifact_id
                store = RetainedStateStore(project / '.fruitfly' / ('skills' if key == 'skill-library' else 'memory'), artifacts)
                store.mutate(lambda state, key=key, content=content: state['libraries'].update({key: content}))
            preview = migrate_project(project, personal)
            self.assertEqual('preview', preview['status'])
            self.assertFalse((project / '.fruitfly/skills' / documents['skill-library'][0]['id'] / 'SKILL.md').exists())
            result = migrate_project(project, personal, apply=True)
            skill_path = project / '.fruitfly/skills' / documents['skill-library'][0]['id'] / 'SKILL.md'
            self.assertIn(documents['skill-library'][0]['body'], skill_path.read_text())
            self.assertTrue((project / '.fruitfly/memory/preference.md').is_file())
            destination = Path(result['destination'])
            self.assertTrue((destination / 'state/skills/state.json').is_file())
            self.assertTrue((destination / 'state/memory/state.json').is_file())
            migrated = RetainedStateStore(destination / 'state/memory', DataArtifactStore(destination / 'artifacts'))
            self.assertEqual(canonical_json(documents['memory-library']), migrated.library('memory-library'))
