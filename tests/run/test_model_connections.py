"""Subscription drafts use the existing configuration and runtime lifecycle."""
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest

import yaml
from unittest.mock import AsyncMock, patch
from fruitfly_agent.run import RunApplicationFactory
from fruitfly_agent.providers.registry import default_registry, load_model_specs
from fruitfly_agent.interactive import TerminalConfigurationFrontend
from tests.support.connections import connection_service, account_record, seed_directory
from tests.support.provider_streams import SDKStream
from tests.support.terminal import MenuScriptedLines, ScriptedLines

class ModelConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.service = connection_service(self.root / 'user')
        self.service.credentials().modify('account-a', lambda _: account_record(integration='opencode-go'))
        seed_directory(self.service, count=20)
        self.registry = default_registry()
        self.registry.credential_store = self.service.credentials()
        self.factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment={}, allow_incomplete=True,
            connection_service=self.service, provider_registry=self.registry)
        self.setup = self.factory.configuration.model_setup
        self.connections = self.setup.connections

    def test_selected_model_only_is_saved_and_discard_preserves_account(self):
        self.connections.stage('opencode-go', 'account-a', 'model-1', 'daily')
        self.assertTrue(self.factory.configuration.snapshot().ready)
        self.assertFalse((self.root / '.fruitfly/models.yaml').exists())
        self.factory.configuration.reset()
        self.assertTrue(self.service.ready('opencode-go', 'account-a'))
        self.assertFalse(self.setup.changed)
        self.connections.stage('opencode-go', 'account-a', 'model-2', 'daily')
        self.factory.configuration.save()
        catalog = self.root / '.fruitfly/models.yaml'
        self.assertEqual(set(load_model_specs(catalog)), {'daily'})
        self.assertFalse(catalog.with_name('subscriptions.yaml').exists())
        text = catalog.read_text()
        self.assertIn('connection:', text)
        self.assertNotIn('access_token', text)
        self.assertNotIn('offline-token', text)
        self.factory.reload_configuration()
        self.assertTrue(self.factory.configuration.snapshot().ready)

    def test_unreferenced_neighbor_does_not_enter_model_roles(self):
        from tests.support.run import _write_catalog

        _write_catalog(self.root / '.fruitfly/subscriptions.yaml', {'neighbor': 'offline'})
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.factory.configuration.save()
        profile = self.factory.configuration.profile()
        self.assertIsNone(profile.subscription_catalog)
        self.assertEqual(set(self.setup.models(profile)), {'daily'})

    async def test_empty_subscription_catalog_saves_returns_and_opens_new_session(self):
        from dataclasses import replace
        import yaml

        primary = self.root / '.fruitfly/models.yaml'
        primary.parent.mkdir(parents=True, exist_ok=True)
        primary.write_text('models: {} # Keep models\nconnections: {} # Keep connections\n'
                           'metadata: {authored: true}\n')
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        output = io.StringIO()
        frontend = TerminalConfigurationFrontend(self.factory.configuration,
            input_stream=io.StringIO(), output_stream=output,
            line_editor=MenuScriptedLines(output, 'back', '@Save and return',
                'q', '@Discard changes'))
        result = frontend.run_for_startup()
        self.assertTrue(result.saved, output.getvalue())
        self.assertIn('Save and return', output.getvalue())
        self.assertNotIn('Could not save configuration', output.getvalue())
        text = primary.read_text()
        self.assertIn('# Keep models', text)
        self.assertIn('# Keep connections', text)
        self.assertEqual(yaml.safe_load(text)['metadata'], {'authored': True})
        self.factory.reload_configuration()
        self.assertTrue(self.factory.configuration.snapshot().ready)
        self.assertEqual(self.factory.configuration.profile().model_profile, 'daily')
        client = NS(base_url='https://opencode.ai/inference/go/v1', close=AsyncMock(),
            chat=NS(completions=NS(create=AsyncMock())))
        with patch('openai.AsyncOpenAI', return_value=client):
            handle = await self.factory.open(resume=False, session_path=self.root / 'session.jsonl')
        try:
            client.chat.completions.create.assert_not_called()
        finally:
            await handle.close()

    def test_wizard_stages_key_variable_and_only_confirmed_model_options(self):
        from dataclasses import replace
        self.setup.environment['OPENCODE_GO_KEY'] = 'offline-go-token'
        account = self.connections.use_key_variable('opencode-go', 'OPENCODE_GO_KEY')
        snapshot = seed_directory(self.service, account=account)
        scope = self.service.scope('opencode-go', account)
        row = {**snapshot.models[0], 'options': {'reasoning_effort': ['high']}}
        self.service.cache.write(scope, replace(snapshot, models=(row,)), complete=True)
        with self.assertRaisesRegex(ValueError, 'does not confirm'):
            self.connections.stage('opencode-go', account, 'model-0', 'daily',
                                   parameters={'reasoning_effort': 'low'})
        self.assertFalse(self.setup.changed)
        self.connections.stage('opencode-go', account, 'model-0', 'daily',
                               parameters={'reasoning_effort': 'high'})
        self.factory.configuration.save()
        catalog = self.root / '.fruitfly/models.yaml'
        spec = load_model_specs(catalog)['daily']
        self.assertEqual(spec.parameters, {'reasoning_effort': 'high'})
        self.assertEqual(spec.access['credential'], {'env': 'OPENCODE_GO_KEY'})
        self.assertNotIn('offline-go-token', catalog.read_text())

    def test_workspace_secret_file_makes_environment_connection_ready(self):
        import yaml
        from fruitfly_agent.providers.config import load_env

        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.factory.configuration.save()
        directory = self.root / '.fruitfly'
        catalog = directory / 'models.yaml'
        document = yaml.safe_load(catalog.read_text())
        connection = next(iter(document['connections'].values()))
        connection.pop('account')
        connection['credential'] = {'env': 'OPENCODE_GO_KEY'}
        catalog.write_text(yaml.safe_dump(document))
        secret_file = directory / 'secrets.env'
        secret_file.write_text('OPENCODE_GO_KEY=offline-go-token\n')
        secret_file.chmod(0o600)
        factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment=load_env(secret_file), allow_incomplete=True)
        self.assertTrue(factory.configuration.snapshot().ready)
        self.assertNotIn('offline-go-token', catalog.read_text())

    def test_export_preserves_subscription_alias_and_does_not_copy_secrets(self):
        from fruitfly_agent.run.configuration.export import export_configuration
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.factory.configuration.save()
        destination = self.root.resolve() / 'export'
        export_configuration(self.root / '.fruitfly/config.yaml', destination, apply=True)
        exported = load_model_specs(destination / 'models.yaml')
        self.assertEqual(exported['daily'].model, 'model-0')
        self.assertNotIn('offline-token', (destination / 'models.yaml').read_text())
        self.assertFalse((destination / 'secrets.env').exists())

    def test_first_api_model_can_be_added_after_subscription_only_setup(self):
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.factory.configuration.save()
        primary = self.root / '.fruitfly/models.yaml'
        companion = primary.with_name('subscriptions.yaml')
        saved = load_model_specs(primary)['daily']
        self.setup.stage('openai', dict(profile='api', model='offline-model', base_url='',
            context_window='8192', max_output_tokens='1024', api_key_env=''), 'fixture-api-key')
        self.factory.configuration.save()
        self.assertEqual(set(load_model_specs(primary)), {'api', 'daily'})
        self.assertEqual(load_model_specs(primary)['daily'], saved)
        self.assertFalse(companion.exists())

    def test_cancelled_selection_and_concurrent_source_change_do_not_publish(self):
        self.connections.stage('opencode-go', 'account-a', 'model-1', 'daily')
        catalog = self.root / '.fruitfly/models.yaml'
        catalog.parent.mkdir(parents=True, exist_ok=True)
        catalog.write_text('models: {}\nmetadata: {authored: true}\n')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.factory.configuration.save()
        self.assertIn('authored: true', catalog.read_text())

    def test_search_favorites_and_recent_do_not_expand_project_configuration(self):
        self.assertEqual(len(self.connections.models('opencode-go', 'account-a')), 20)
        self.assertEqual(len(self.connections.models('opencode-go', 'account-a', 'model-19')), 1)
        self.connections.toggle_favorite('opencode-go', 'account-a', 'model-19')
        self.assertEqual(self.connections.models('opencode-go', 'account-a')[0].id, 'model-19')
        self.assertFalse(self.setup.changed)
        self.connections.stage('opencode-go', 'account-a', 'model-3', 'daily')
        self.assertTrue(next(m for m in self.connections.models('opencode-go', 'account-a') if m.id == 'model-3').recent)

    def test_menu_can_select_a_cached_subscription_model_without_network(self):
        output = io.StringIO()
        # Subscription, Go, saved account, model, Use model, alias, Stage, save/start.
        frontend = TerminalConfigurationFrontend(self.factory.configuration, input_stream=io.StringIO(),
            output_stream=output, line_editor=ScriptedLines('2', '1', '1', '1', '1', 'daily', '2', '1'))
        with patch('httpx.get') as network:
            result = frontend.run()
        self.assertTrue(result.saved)
        network.assert_not_called()
        self.assertEqual(load_model_specs(self.root / '.fruitfly/models.yaml')['daily'].model, 'model-0')
        self.assertIn('Subscription · OpenCode Go', output.getvalue())

    async def test_saved_subscription_assembles_and_reports_real_usage_without_key_environment(self):
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.factory.configuration.save()
        self.factory.reload_configuration()
        usage = NS(prompt_tokens=12, completion_tokens=4, prompt_tokens_details=None, completion_tokens_details=None,
            opencode={'billing_source': 'go', 'allowance': .01}, cost=0)
        stream = SDKStream([NS(choices=[NS(index=0, finish_reason='stop', delta=NS(content='done'))], usage=usage)])
        client = NS(base_url='https://opencode.ai/inference/go/v1', close=AsyncMock(),
            chat=NS(completions=NS(create=AsyncMock(return_value=stream))))
        with patch('openai.AsyncOpenAI', return_value=client):
            handle = await self.factory.open(resume=False, session_path=self.root / 'session.jsonl')
        try:
            result = await handle.session.submit('hello')
            self.assertFalse(result.is_error)
            self.assertEqual(result.messages[-1].usage.input_tokens, 12)
            request = client.chat.completions.create.call_args.kwargs
            self.assertIn('x-opencode-session', request['extra_headers'])
            self.assertEqual(client.api_key, 'offline-token-a')
            self.assertNotIn('offline-token-a', (self.root / 'session.jsonl').read_text())
        finally:
            await handle.close()

    def test_subscription_limit_update_keeps_explicit_audio_encoding(self):
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.factory.configuration.save()
        catalog = self.root / '.fruitfly/models.yaml'
        doc = yaml.safe_load(catalog.read_text())
        doc['models']['daily']['capabilities'].update(input_modalities=['text', 'audio'])
        doc['models']['daily']['media'] = {'audio': {'encoding': 'data_url'}}
        catalog.write_text(yaml.safe_dump(doc))
        self.factory.reload_configuration()
        self.factory.configuration.model_setup.connections.stage(
            'opencode-go', 'account-a', 'model-0', 'daily', 4096, 1024)
        self.factory.configuration.save()
        spec = load_model_specs(catalog)['daily']
        self.assertEqual(spec.context_window, 4096)
        self.assertTrue(spec.capabilities.audio and spec.media["audio"]["encoding"] == "data_url")

    def test_second_model_reuses_connection_and_explicit_limit_update_preserves_authored_options(self):
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.factory.configuration.save()
        catalog = self.root / '.fruitfly/models.yaml'
        catalog.write_text('# authored header\n' + catalog.read_text().replace(
            '    model: model-0\n', '    model: model-0\n    parameters: {temperature: 0.2} # keep option\n'))
        self.factory.reload_configuration()
        self.setup = self.factory.configuration.model_setup
        self.connections = self.setup.connections
        self.connections.stage('opencode-go', 'account-a', 'model-1', 'secondary')
        self.factory.configuration.save()
        import yaml
        self.assertEqual(len(yaml.safe_load(catalog.read_text())['connections']), 1)
        seed_directory(self.service, count=20)
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily', 4096, 1024)
        self.factory.configuration.save()
        models = load_model_specs(catalog)
        self.assertEqual(models['daily'].context_window, 4096)
        self.assertEqual(models['daily'].parameters, {'temperature': .2})
        self.assertIn('# authored header', catalog.read_text())
        self.assertIn('# keep option', catalog.read_text())
        self.connections.edit_parameters('daily', {'temperature': .4})
        self.assertEqual(load_model_specs(catalog)['daily'].parameters, {'temperature': .2})
        self.factory.configuration.save()
        self.assertEqual(load_model_specs(catalog)['daily'].parameters, {'temperature': .4})
        self.assertIn('# keep option', catalog.read_text())


    def test_chatgpt_cannot_reserve_a_smaller_unenforced_output_limit(self):
        self.service.credentials().modify('chat-account', lambda _: account_record(account='chat-account'))
        seed_directory(self.service, integration='chatgpt', account='chat-account')
        with self.assertRaisesRegex(ValueError, 'cannot enforce'):
            self.connections.stage('chatgpt', 'chat-account', 'model-0', 'unsafe', 8192, 32)
        self.assertFalse(self.setup.changed)


    def test_subscription_credential_action_opens_account_management_without_secret_input(self):
        from fruitfly_agent.interactive.terminal.features.configuration.model_setup import configure_credential
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        self.assertEqual(self.setup.authentication_kind('daily'), 'account')
        frontend = TerminalConfigurationFrontend(self.factory.configuration, input_stream=io.StringIO(),
            output_stream=io.StringIO(), line_editor=ScriptedLines())
        with patch('fruitfly_agent.interactive.terminal.features.configuration.model_connections.manage_connections') as manage:
            configure_credential(frontend._model_form(), self.setup, 'daily')
        manage.assert_called_once()
        self.assertEqual(frontend.input.tell(), 0)

    def test_connection_inspection_rejects_duplicate_names_across_declared_catalogs(self):
        from dataclasses import replace
        text = ('models: {}\nconnections:\n  shared:\n'
                '    api: {sdk: openai, protocol: responses, api_key_env: FIXTURE_KEY}\n')
        primary = self.root / '.fruitfly/models.yaml'
        primary.parent.mkdir(parents=True, exist_ok=True)
        primary.write_text(text)
        companion = primary.with_name('subscriptions.yaml')
        companion.write_text(text)
        self.factory.configuration.stage_profile(replace(self.factory.configuration.profile(),
            subscription_catalog='subscriptions.yaml'))
        with self.assertRaisesRegex(ValueError, 'Duplicate connection names'):
            self.connections.accounts()
        self.assertFalse(self.factory.configuration.snapshot().ready)
        self.assertEqual(primary.read_text(), text)
        self.assertEqual(companion.read_text(), text)

    async def test_subscription_save_returns_and_starts_with_an_unselected_blank_profile(self):
        from dataclasses import replace
        from fruitfly_agent.run.configuration.profile import HarnessConfig, load_harness_config, save_harness_config
        from tests.support.run import _write_catalog

        primary = self.root / '.fruitfly/models.yaml'
        _write_catalog(primary, {'api-a': 'first', 'api-b': 'second'})
        from fruitfly_agent.run.configuration.scaffolding import system_templates
        path = self.factory.configuration.config_path
        path.write_text(system_templates()['default-config.yaml'])
        profile = replace(load_harness_config(path).select(), model_profile='api-a')
        unused = replace(profile, profile_id='project-default', model_profile=None,
                         model_roles={key: value for key, value in profile.model_roles.items() if key != 'executor'})
        save_harness_config(path, HarnessConfig(profile.profile_id,
            {profile.profile_id: profile, unused.profile_id: unused}))
        self.factory.reload_configuration()
        controller = self.factory.configuration
        before = load_model_specs(primary)
        original_unused = load_harness_config(path).profiles['project-default'].to_dict()
        output = io.StringIO()
        frontend = TerminalConfigurationFrontend(controller, input_stream=io.StringIO(), output_stream=output,
            line_editor=MenuScriptedLines(output, '@Model', '@Add model…', '@Subscription',
                '@Subscription · OpenCode Go', '1', '1', '@Use model', 'daily', '@Stage model',
                'back', '@Save and return', 'q', '@Discard changes'))
        self.assertTrue(frontend.run_for_startup().saved, output.getvalue())
        self.assertNotIn('Could not save configuration', output.getvalue())
        after = load_model_specs(primary)
        self.assertEqual({key: after[key] for key in before}, before)
        saved = load_harness_config(path)
        self.assertEqual(saved.select().model_profile, 'daily')
        self.assertEqual(saved.profiles['project-default'].to_dict(), original_unused)
        self.factory.reload_configuration()
        self.assertTrue(self.factory.configuration.snapshot().ready)
        client = NS(base_url='https://opencode.ai/inference/go/v1', close=AsyncMock(),
            chat=NS(completions=NS(create=AsyncMock())))
        with patch('openai.AsyncOpenAI', return_value=client):
            handle = await self.factory.open(resume=False, session_path=self.root / 'session.jsonl')
        try:
            client.chat.completions.create.assert_not_called()
        finally:
            await handle.close()

    def test_save_allows_unselected_executor_but_rejects_invalid_explicit_reference(self):
        from dataclasses import replace
        from fruitfly_agent.runtime_spec.profiles import load_harness_config
        from tests.support.run import _write_catalog

        _write_catalog(self.root / '.fruitfly/models.yaml', {'api-a': 'first', 'api-b': 'second'})
        controller = self.factory.configuration
        selected = replace(controller.profile(), model_profile=None)
        unused = replace(selected, profile_id='unused')
        for setup in (self.setup, None):
            with self.subTest(setup=setup is not None):
                controller.model_setup = setup
                controller.stage_profile(selected)
                controller.stage_profile(unused)
                report = controller.snapshot()
                problem = next(problem for problem in report.problems if problem.code == 'missing_model')
                self.assertEqual(problem.operations, ('start', 'apply'))
                controller.save()
                self.assertIsNone(load_harness_config(controller.config_path).select().model_profile)
                saved = controller.config_path.read_bytes()
                controller.stage_profile(replace(unused, model_profile='missing'))
                with self.assertRaises(ValueError):
                    controller.save()
                self.assertEqual(controller.config_path.read_bytes(), saved)
        controller.model_setup = self.setup

    def test_consolidation_preserves_aliases_and_later_subscription_edits(self):
        from fruitfly_agent.run.configuration.conversion import consolidate_catalogs
        from dataclasses import replace

        controller = self.factory.configuration
        primary = self.root / '.fruitfly/models.yaml'
        primary.parent.mkdir(parents=True, exist_ok=True)
        primary.write_text('models: {}\n')
        primary.with_name('subscriptions.yaml').write_text('models: {}\n')
        self.connections.stage('opencode-go', 'account-a', 'model-0', 'daily')
        controller.save()
        config = controller.config_path
        primary.rename(primary.with_name('subscriptions.yaml'))
        primary.write_text('models: {}\n')
        profile = replace(controller.profile(), subscription_catalog='subscriptions.yaml')
        authored = profile.to_dict()
        authored['models'].update(catalog='models.yaml', subscriptions='subscriptions.yaml')
        config.write_text(yaml.safe_dump({'default_profile': profile.profile_id,
            'profiles': {profile.profile_id: authored}}))
        from fruitfly_agent.runtime_spec.profiles import load_harness_config
        with self.assertRaisesRegex(ValueError, 'profile models'):
            load_harness_config(config)
        sources = profile.model_sources(config)
        expected = load_model_specs(*sources)
        originals = {path: path.read_bytes() for path in (*sources, config)}
        target = consolidate_catalogs(config)
        self.assertFalse(target.exists())
        self.assertEqual(config.read_bytes(), originals[config])
        self.assertEqual(consolidate_catalogs(config, apply=True), target)
        self.assertEqual(load_model_specs(target), expected)
        self.assertEqual(yaml.safe_load(config.read_bytes())['models'], {'file': target.name})
        self.assertEqual(config.with_suffix('.yaml.before-consolidation.bak').read_bytes(), originals[config])
        self.factory.reload_configuration()
        controller = self.factory.configuration
        self.assertEqual(controller.profile().model_sources(config), (target,))
        controller.model_setup.connections.stage('opencode-go', 'account-a', 'model-1', 'second')
        controller.save()
        self.assertEqual(set(load_model_specs(target)), {'daily', 'second'})
        self.assertEqual(controller.profile().model_sources(config), (target,))
        for path in sources:
            self.assertEqual(path.read_bytes(), originals[path])
