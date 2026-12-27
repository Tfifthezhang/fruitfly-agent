"""Canonical discovery and explicit custom catalogs remain separate, offline."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tests.support.configuration import MockConfiguration
from fruitfly_agent.providers.config import load_env
from fruitfly_agent.providers.workspace import WorkspacePaths
from fruitfly_agent.run.application import RunApplicationFactory
from fruitfly_agent.run import cli
from fruitfly_agent.run.configuration import HarnessConfig, HarnessProfile, save_harness_config
from tests.support.run import _args, _write_catalog


class ConfigurationPathsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.paths = WorkspacePaths(self.root)
        self.paths.models.parent.mkdir()

    def test_instruction_budget_preserves_utf8_and_validates_the_entire_source(self):
        from fruitfly_agent.run.configuration.project_instructions import (
            ProjectInstructionPolicy, decode_project_instructions, load_project_instructions)

        policy = ProjectInstructionPolicy()
        exact = 'a' * 32768
        self.assertEqual(exact, policy.prepare(exact).prompt)
        for text, expected in [('Ａ' * 10923, 'Ａ' * 10922),
                               ('first\n' + exact, 'first\n'),
                               ('first\n\nsecond\n' + exact, 'first\n\n')]:
            with self.subTest(expected_length=len(expected)):
                result = policy.prepare(decode_project_instructions(text.encode()))
                self.assertEqual(text, result.source)
                self.assertEqual(expected, result.excerpt)
                self.assertIn('AGENTS.md truncated', result.prompt)
                self.assertIn(f'character_offset={len(expected)}', result.prompt)
        path = self.root / 'AGENTS.md'
        path.write_bytes(exact.encode() + b'\xff')
        with self.assertRaisesRegex(ValueError, 'UTF-8'):
            load_project_instructions(self.root)
        path.write_bytes(b' ' * 32769)
        self.assertEqual('', load_project_instructions(self.root))
        with self.assertRaisesRegex(ValueError, 'budget'):
            ProjectInstructionPolicy(0)
        with path.open('wb') as stream:
            stream.truncate(10 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, 'capture limit'):
            load_project_instructions(self.root)

    async def test_cli_reads_only_canonical_secrets_and_process_values_win(self):
        (self.root / '.env').write_text('OLD_ONLY=fixture\nFAKE_KEY=old-fixture\n')
        personal_secrets = self.root / 'isolated-home/.fruitfly/secrets.env'
        personal_secrets.parent.mkdir(parents=True)
        personal_secrets.write_text('FAKE_KEY=current-fixture\nNEW_ONLY=value\n')
        self.paths.secrets.write_text('PROJECT_ONLY=ignored-fixture\n')
        frontend = Mock()
        frontend.run.return_value = 'exit'
        errors = io.StringIO()
        with patch.object(Path, 'home', return_value=self.root / 'isolated-home'), patch.dict(
            os.environ, {'FAKE_KEY': ''}, clear=True
        ), patch.object(
            cli, 'RunApplicationFactory'
        ) as factory, patch.object(cli, 'TerminalStartupFrontend', return_value=frontend), contextlib.redirect_stderr(errors):
            factory.return_value.configuration.snapshot.return_value = MockConfiguration(model='offline').snapshot()
            self.assertEqual(await cli.run_cli(_args(cwd=str(self.root))), 0)
        env = factory.call_args.kwargs['environment']
        self.assertEqual(env['FAKE_KEY'], '')
        self.assertEqual(env['NEW_ONLY'], 'value')
        self.assertNotIn('OLD_ONLY', env)
        self.assertNotIn('PROJECT_ONLY', env)
        self.assertEqual(errors.getvalue(), '')

    async def test_daily_factory_uses_personal_profile_and_captures_exact_workspace_guidance(self):
        from fruitfly_agent.interactive import AgentApplication
        from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths
        from tests.support.faux_provider import FauxProvider

        personal = self.root / 'personal'
        _write_catalog(personal / 'models.yaml', {'offline': 'fixture'})
        paths = DailyConfigurationPaths.resolve(self.root, None, personal_root=personal)
        self.assertEqual(personal / 'config.yaml', paths.config)
        guidance = self.root / 'AGENTS.md'
        uppercase = self.root / 'agent.md'
        uppercase.write_text('Separate uppercase file')
        guidance.write_text('Use project conventions.\n')
        provider = FauxProvider()
        registry = Mock()
        registry.create.return_value = provider
        factory = RunApplicationFactory(cwd=self.root, environment={}, provider_registry=registry,
            daily_paths=paths, use_project_instructions=True, user_root=paths.workspace_memory_host)
        app = AgentApplication(factory)
        self.addAsyncCleanup(app.close)
        await app.start()
        path = Path(app.status.session_path)
        self.assertTrue(path.is_relative_to(paths.workspace_state))
        provider.respond_text('Ready.')
        await app.submit('Hello.')
        first = provider.calls[0]['system_prompt']
        self.assertIn('Use project conventions.', first)
        self.assertNotIn('Separate uppercase file', first)
        reference = app.runtime_manifest['harness']['project_instructions']['content_hash']
        self.assertEqual('Use project conventions.\n', factory.artifact_store.read_text(reference))
        guidance.write_text('Use updated project conventions.')
        await app.close()
        await app.start(resume=True, session_path=path)
        provider.respond_text('Ready again.')
        await app.submit('Continue.')
        self.assertIn('Use updated project conventions.', provider.calls[-1]['system_prompt'])

    def test_daily_paths_ignore_project_configuration_and_catalog(self):
        from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths
        personal = self.root / 'personal'
        (self.root / '.fruitfly/config.yaml').write_text('invalid project config')
        self.paths.models.write_text('invalid project models')
        paths = DailyConfigurationPaths.resolve(self.root, None, personal_root=personal)
        self.assertEqual(personal / 'config.yaml', paths.config)
        self.assertTrue(paths.workspace_state.is_relative_to(personal / 'projects'))
        other = DailyConfigurationPaths.resolve(self.root / 'other', None, personal_root=personal)
        self.assertEqual(paths.config, other.config)
        self.assertNotEqual(paths.workspace_state, other.workspace_state)

    def test_discovery_does_not_fall_back_to_root_models_or_dotenv(self):
        _write_catalog(self.root / 'models.yaml', {'old': 'unused-model'})
        (self.root / '.env').write_text('OLD_ONLY=unused-fixture\n')
        self.assertIsNone(self.paths.model_catalog())
        self.assertEqual(load_env(self.paths.secret_file()), {})
        factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment={}, allow_incomplete=True)
        self.assertIsNone(factory.selection.profile.model_profile)
        _write_catalog(self.paths.models, {'current': 'current-model'})
        factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment={})
        self.assertEqual(factory.selection.profile.model_profile, 'current')

    def test_migration_is_scoped_and_repeated_runs_preserve_source(self):
        from fruitfly_agent.improvement.contracts.versions import canonical_json
        from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths
        from fruitfly_agent.run.storage.artifacts import DataArtifactStore
        from fruitfly_agent.run.storage.retained_state import RetainedStateStore
        from fruitfly_agent.run.storage.workspace_migration import migrate_daily_workspace
        from tests.support.retained import memory

        personal = self.root / 'personal'
        first = DailyConfigurationPaths.resolve(self.root, None, personal_root=personal)
        second = DailyConfigurationPaths.resolve(self.root / 'other', None, personal_root=personal)
        old = RetainedStateStore(first.legacy_memory_host / 'memory',
                                 DataArtifactStore(first.legacy_memory_host / 'artifacts'))
        reference = old.artifacts.put_text(canonical_json([memory()])).artifact_id
        old.mutate(lambda state: state['libraries'].update({'memory-library': reference}))
        before = (old.root / 'state.json').read_bytes()
        migrate_daily_workspace(second)
        self.assertFalse((second.workspace_memory_host / 'memory/state.json').exists())
        migrate_daily_workspace(first)
        migrate_daily_workspace(first)
        self.assertEqual(before, (old.root / 'state.json').read_bytes())
        self.assertEqual(before, (first.workspace_memory_host / 'memory/state.json').read_bytes())

    async def test_cli_selects_directory_before_start_then_switches_with_cd(self):
        from tests.support.faux_provider import FauxProvider

        home = self.root / 'home'
        _write_catalog(home / '.fruitfly/models.yaml', {'offline': 'fixture'})
        (home / '.fruitfly/secrets.env').write_text('TEST_API_KEY=offline-placeholder\n')
        for name in ('first-workspace', 'second-workspace'):
            memory = self.root / name / '.fruitfly/memory'
            memory.mkdir(parents=True)
            (memory / (name + '.md')).write_text('Retained workspace guidance.')
        provider = FauxProvider()
        registry = Mock()
        registry.create.return_value = provider
        output = io.StringIO()
        dialogue = io.StringIO('4\n1\n../second-workspace\nback\n1\n1\n/memory\n/cd ../first-workspace\n/memory\n/exit\n')
        with patch.object(Path, 'home', return_value=home), patch(
                'sys.stdin', dialogue), patch(
                'fruitfly_agent.run.runtime.assembly.default_registry', return_value=registry), contextlib.redirect_stdout(output):
            result = await cli.run_cli(_args(cwd=str(self.root / 'first-workspace')))
        self.assertEqual(0, result)
        rendered = output.getvalue()
        self.assertIn('Working directory set to', rendered)
        entries = rendered.split('Retained entries')
        self.assertEqual(3, len(entries))
        self.assertRegex(entries[1], r'(?m)^│ second-workspace +')
        self.assertRegex(entries[2], r'(?m)^│ first-workspace +')
        self.assertEqual([], provider.calls)

    async def test_switching_workspaces_loads_new_guidance_and_keeps_old_session(self):
        from fruitfly_agent.interactive import AgentApplication
        from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths
        from tests.support.faux_provider import FauxProvider

        personal = self.root / 'personal'
        _write_catalog(personal / 'models.yaml', {'offline': 'fixture'})
        provider = FauxProvider()
        registry = Mock()
        registry.create.return_value = provider
        factories = []
        for name in ('first', 'second'):
            workspace = self.root / name
            workspace.mkdir()
            (workspace / 'AGENTS.md').write_text(f'Guidance for {name}.')
            paths = DailyConfigurationPaths.resolve(workspace, None, personal_root=personal)
            factories.append(RunApplicationFactory(cwd=workspace, environment={}, provider_registry=registry,
                daily_paths=paths, use_project_instructions=True, user_root=paths.workspace_memory_host))
        app = AgentApplication(factories[0])
        self.addAsyncCleanup(app.close)
        await app.start()
        note = factories[0].cwd / '.fruitfly/memory/fixture.md'
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text('First retained body.')
        first = app.status.session_path
        provider.respond_text('First response.')
        await app.submit('First task.')
        self.assertEqual(['First retained body.'], [row['body'] for row in app.retained_state('memory')['entries']])
        note.write_text('Edited retained body.')
        provider.respond_text('Acknowledged.')
        await app.submit('Read changed memory.')
        self.assertEqual(['Edited retained body.'], [row['body'] for row in app.retained_state('memory')['entries']])
        note.unlink()
        provider.respond_text('Acknowledged.')
        await app.submit('Refresh removed memory.')
        self.assertEqual([], app.retained_state('memory')['entries'])
        await app.replace_factory(factories[1], preserve_session=False)
        self.assertNotEqual(first, app.status.session_path)
        self.assertEqual(str(factories[1].cwd), app.status.working_directory)
        self.assertEqual(0, app.status.message_count)
        provider.respond_text('Second response.')
        await app.submit('Second task.')
        self.assertIn('Guidance for second.', provider.calls[-1]['system_prompt'])
        self.assertNotIn('Guidance for first.', provider.calls[-1]['system_prompt'])
        await app.replace_factory(factories[0], preserve_session=False)
        await app.resume(first)
        self.assertEqual(first, app.status.session_path)

    def test_explicit_custom_catalog_is_supported_without_implicit_discovery(self):
        custom = self.root / 'custom-models.yaml'
        _write_catalog(custom, {'explicit': 'explicit-model'})
        save_harness_config(self.root / '.fruitfly/config.yaml', HarnessConfig('work', {
            'work': HarnessProfile('work', '../custom-models.yaml', 'explicit')}))
        _write_catalog(self.paths.models, {'default': 'default-model'})
        factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment={})
        self.assertEqual(factory.selection.profile.model_profile, 'explicit')
        self.assertEqual(factory.selection.profile.model_catalog, '../custom-models.yaml')

    def test_wizard_writes_canonical_secrets_and_keeps_unrelated_root_files(self):
        _write_catalog(self.paths.models, {'offline': 'offline-model'})
        root_secret = self.root / '.env'
        root_secret.write_text('UNRELATED=leave-this-file\n')
        factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment={})
        factory.configuration.model_setup.stage('openai', dict(profile='added', model='offline',
            context_window='8192', max_output_tokens='1024', base_url='', api_key_env=''), 'offline-placeholder')
        factory.configuration.save()
        self.assertIn('FRUITFLY_MODEL_ADDED_API_KEY', load_env(self.paths.secrets))
        self.assertEqual(root_secret.read_text(), 'UNRELATED=leave-this-file\n')
        self.assertEqual(self.paths.secrets.stat().st_mode & 0o777, 0o600)

    async def test_prepare_workspace_storage_imports_legacy_memory_into_markdown(self):
        from fruitfly_agent.improvement.contracts.versions import canonical_json
        from fruitfly_agent.interactive import AgentApplication
        from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths
        from fruitfly_agent.run.storage.artifacts import DataArtifactStore
        from fruitfly_agent.run.storage.retained_state import RetainedStateStore
        from tests.support.faux_provider import FauxProvider
        from tests.support.retained import memory

        personal = self.root / 'personal'
        _write_catalog(personal / 'models.yaml', {'offline': 'offline-model'})
        legacy = RetainedStateStore(self.root / '.fruitfly/memory',
                                    DataArtifactStore(self.root / '.fruitfly/artifacts'))
        reference = legacy.artifacts.put_text(canonical_json([memory()])).artifact_id
        legacy.mutate(lambda state: state['libraries'].update({'memory-library': reference}))

        paths = DailyConfigurationPaths.resolve(self.root, None, personal_root=personal)
        provider = FauxProvider()
        registry = Mock()
        registry.create.return_value = provider
        factory = RunApplicationFactory(
            cwd=self.root, user_root=paths.workspace_memory_host, daily_paths=paths,
            environment={'TEST_API_KEY': 'offline-placeholder'}, provider_registry=registry,
        )
        factory.prepare_workspace_storage()
        layer_file = self.root / '.fruitfly/memory/preference.md'
        self.assertFalse(layer_file.exists())
        from fruitfly_agent.lab.catalog import configuration_surfaces
        surface = configuration_surfaces(factory.catalog)['memory-library'][1]
        def validate(entries):
            import json
            return json.loads(surface.normalize({'content': {'documents': canonical_json(entries)}})['content']['documents'])
        factory.retained_store.import_workspace(self.root, workspace=self.root,
                                               validators={'memory-library': validate})
        factory.prepare_workspace_storage()
        self.assertTrue(layer_file.is_file())
        self.assertEqual([], list((self.root / '.fruitfly/memory').glob('generated-*.md')))
        app = AgentApplication(factory)
        try:
            await app.start()
            entries = app.retained_state('memory')['entries']
            self.assertEqual(1, len(entries))
            self.assertEqual(memory()['body'], entries[0]['body'])
            # Editing the layered Markdown updates the entry on the next turn without losing provenance.
            layer_file.write_text(layer_file.read_text(encoding='utf-8').replace(memory()['body'], 'Edited layered note.'), encoding='utf-8')
            provider.respond_text('Ok.')
            await app.submit('Check updated memory.')
            updated = app.retained_state('memory')['entries']
            self.assertEqual('Edited layered note.', updated[0]['body'])
            self.assertEqual(memory()['provenance'], updated[0]['provenance'])
        finally:
            await app.close()

    def test_layered_memory_retires_deleted_sections_and_consolidates_legacy_files(self):
        import json
        from fruitfly_agent.lab.catalog import MemoryMarkdownCodec
        from fruitfly_agent.run.storage.artifacts import DataArtifactStore
        from fruitfly_agent.run.storage.markdown_memory import MarkdownMemoryStore
        from fruitfly_agent.run.storage.personal_libraries import PersonalLibraries
        from tests.support.retained import memory

        note = memory()
        memory_dir = self.root / '.fruitfly/memory'
        memory_dir.mkdir(parents=True, exist_ok=True)
        (memory_dir / 'generated-legacy.md').write_text(MemoryMarkdownCodec.encode(note), encoding='utf-8')
        (memory_dir / 'feedback.md').write_text('# Feedback\n\n## Prefer uv\nUse uv for Python.\n', encoding='utf-8')
        store = MarkdownMemoryStore(
            self.root / '.fruitfly/state/memory',
            DataArtifactStore(self.root / '.fruitfly/state/artifacts'),
            directory=memory_dir,
            scope='project',
        )
        store.materialize_checkpoint()
        self.assertFalse((memory_dir / 'generated-legacy.md').exists())
        self.assertTrue((memory_dir / 'preference.md').is_file())
        self.assertTrue((memory_dir / 'feedback.md').is_file())

        # Deleting preference.md retires its entries without resurrecting them on mutate.
        (memory_dir / 'preference.md').unlink()
        store.mutate(lambda state: None)
        self.assertFalse((memory_dir / 'preference.md').exists())
        loaded = json.loads(store.artifacts.read_text(store.read()['libraries']['memory-library']))
        self.assertEqual(['feedback'], [row['kind'] for row in loaded])

        personal = PersonalLibraries(self.root / 'personal-root')
        self.assertEqual(self.root / 'personal-root/state/memory', personal.stores['memory'].root)
        self.assertEqual(self.root / 'personal-root/state/artifacts', personal.stores['memory'].artifacts.root)

    async def test_promotion_queue_filters_project_paths_and_consolidates_across_workspaces(self):
        import json
        from fruitfly_agent.lab.catalog import is_promotable_entry
        from fruitfly_agent.lab.context_manager.augmentation.memory.methods.file_memory.config import MaintenanceConfig
        from fruitfly_agent.lab.context_manager.augmentation.memory.methods.file_memory.maintenance import ThresholdMaintenance
        from fruitfly_agent.run.storage.personal_libraries import PersonalLibraries

        self.assertFalse(is_promotable_entry({
            'id': 'memory-local', 'kind': 'preference', 'scope': 'project', 'status': 'active',
            'subject': 'test', 'applicability': 'repo', 'body': 'Run pytest in /Users/foo/bar.',
        }))
        pref_a = {
            'id': 'memory-pref-a', 'kind': 'preference', 'scope': 'project', 'status': 'active',
            'subject': 'Concise replies', 'description': 'Prefer concise replies.',
            'applicability': 'General responses', 'body': 'Keep replies concise.',
        }
        pref_b = {
            'id': 'memory-pref-b', 'kind': 'preference', 'scope': 'project', 'status': 'active',
            'subject': 'Direct tables', 'description': 'Prefer comparison tables.',
            'applicability': 'General responses', 'body': 'Use Markdown tables for comparisons.',
        }
        self.assertTrue(is_promotable_entry(pref_a))

        personal = PersonalLibraries(self.root / 'personal-promo')
        personal.promotion_queue.enqueue([pref_a], workspace_key='ws-a')
        self.assertEqual([], personal.promotion_queue.due(threshold=5))
        personal.promotion_queue.enqueue([pref_b], workspace_key='ws-b')
        due = personal.promotion_queue.due(threshold=5)
        self.assertEqual(2, len(due))

        async def fake_complete(instructions, prompt):
            return json.dumps([{
                'operation': 'add',
                'evidence_ids': ['promotion:memory-pref-a', 'promotion:memory-pref-b'],
                'entry': {
                    'kind': 'preference',
                    'subject': 'Concise tables',
                    'description': 'Prefer concise replies with tables.',
                    'applicability': 'All workspaces.',
                    'body': 'Keep replies concise and use tables for comparisons.',
                    'supersedes': [],
                },
            }])

        worker = ThresholdMaintenance(MaintenanceConfig(), 'extract', 'consolidate', lambda: None)
        updated = await worker.consolidate_candidates([], due, complete=fake_complete)
        self.assertIsNotNone(updated)
        self.assertEqual('user', updated[0]['scope'])
        personal.promotion_queue.mark_consumed(due)
        self.assertEqual([], personal.promotion_queue.due(threshold=5))

    async def test_applying_source_switch_changes_actual_skill_input_without_touching_sources(self):
        from fruitfly_agent.interactive import AgentApplication
        from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths
        from tests.support.faux_provider import FauxProvider
        personal = self.root / 'personal'
        _write_catalog(personal / 'models.yaml', {'offline': 'fixture'})
        skill = personal / 'skills/global-example/SKILL.md'
        skill.parent.mkdir(parents=True)
        original = '---\nname: global-example\ndescription: Use the personal fixture procedure.\n---\nBody.'
        skill.write_text(original)
        paths = DailyConfigurationPaths.resolve(self.root, None, personal_root=personal)
        provider = FauxProvider()
        registry = Mock(create=Mock(return_value=provider))
        factory = RunApplicationFactory(cwd=self.root, environment={'TEST_API_KEY': 'offline-fixture'},
            provider_registry=registry, daily_paths=paths, user_root=paths.workspace_memory_host)
        factory.configuration.set_parameter('skills', 'enable_user', 'false')
        factory.configuration.save()
        factory.reload_configuration()
        app = AgentApplication(factory)
        self.addAsyncCleanup(app.close)
        await app.start()
        provider.respond_text('First.')
        await app.submit('First task.')
        self.assertNotIn('global-example', provider.calls[-1]['system_prompt'])
        app.configuration.set_parameter('skills', 'enable_user', 'true')
        await app.apply_configuration()
        provider.respond_text('Second.')
        await app.submit('Second task.')
        self.assertIn('global-example', provider.calls[-1]['system_prompt'])
        self.assertEqual(original, skill.read_text())
