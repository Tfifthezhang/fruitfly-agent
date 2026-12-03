"""Portable project sources preserve resources, scope and distinct identities."""
from pathlib import Path
import tempfile
import unittest
from fruitfly_agent.lab.context_manager.augmentation.skills.discovery import discover, PROJECT_ROOTS


class SkillDiscoveryTests(unittest.TestCase):
    def test_all_project_sources_keep_same_named_skills_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for index, source in enumerate(PROJECT_ROOTS):
                skill = root / source / 'example'
                skill.mkdir(parents=True)
                (skill / 'SKILL.md').write_text('---\nname: example\ndescription: Use for fixture tasks.\n---\nBody ' + str(index))
                (skill / 'asset.bin').write_bytes(bytes([index]))
            entries, diagnostics = discover(root)
            self.assertEqual([], diagnostics)
            self.assertEqual(len(PROJECT_ROOTS), len(entries))
            self.assertEqual(len(entries), len({entry['id'] for entry in entries}))
            self.assertEqual({'example'}, {entry['name'] for entry in entries})
            self.assertTrue(all('asset.bin' in entry['bundled_files'] for entry in entries))
            self.assertTrue(all(entry['origin']['source'].startswith('project:') for entry in entries))

    def test_invalid_optional_skill_is_diagnosed_without_losing_valid_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for name, header in [('good', 'description: Use for fixtures.'), ('bad', 'unsupported: value')]:
                skill = root / '.agents/skills' / name
                skill.mkdir(parents=True)
                (skill / 'SKILL.md').write_text('---\nname: ' + name + '\n' + header + '\n---\nBody')
            entries, diagnostics = discover(root)
            self.assertEqual(['good'], [entry['name'] for entry in entries])
            self.assertTrue(diagnostics)

    def test_adopted_content_survives_until_its_authored_source_changes(self):
        from fruitfly_agent.lab.context_manager.augmentation.skills.library import prepare_inputs
        from fruitfly_agent.improvement.contracts.versions import canonical_json
        import json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            skill = root / '.fruitfly/skills/example'
            skill.mkdir(parents=True)
            source = skill / 'SKILL.md'
            source.write_text('---\nname: example\ndescription: Use for fixtures.\n---\nOriginal body.')
            entries, _ = discover(root)
            entries[0]['body'] = 'Verified adopted body.'
            settings = {'root': '.fruitfly/skills', 'enable_project': True, 'enable_user': False, 'enable_builtin': False}
            parameters = {'content': {'documents': canonical_json(entries)}}
            prepared = prepare_inputs(parameters, settings, root, None)
            self.assertEqual('Verified adopted body.', json.loads(prepared.parameters['content']['documents'])[0]['body'])
            source.write_text('---\nname: example\ndescription: Use for fixtures.\n---\nChanged authored body.')
            prepared = prepare_inputs(parameters, settings, root, None)
            self.assertEqual('Changed authored body.', json.loads(prepared.parameters['content']['documents'])[0]['body'])
