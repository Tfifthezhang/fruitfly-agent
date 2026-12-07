"""Guided remote setup, hidden credentials and shared save transaction."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fruitfly_agent.interactive import TerminalConfigurationFrontend
from fruitfly_agent.interactive.terminal.features.configuration.mechanism_setup import run_mechanism_setup
from fruitfly_agent.providers.config import load_env
from fruitfly_agent.run import RunApplicationFactory
from tests.support.run import _write_catalog
from tests.support.terminal import MenuScriptedLines


class MechanismSetupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        _write_catalog(self.root / '.fruitfly/models.yaml', {'offline': 'offline-model'})
        self.factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment={'TEST_API_KEY': 'fixture-model-key'})
        self.configuration = self.factory.configuration
        self.service = self.configuration.mechanism_setup
        self.output = io.StringIO()
        self.initial_changed = self.configuration.changed

    def frontend(self, *lines, secrets='fixture-private-account\nfixture-private-password\n'):
        return TerminalConfigurationFrontend(self.configuration, input_stream=io.StringIO(secrets),
            output_stream=self.output, line_editor=MenuScriptedLines(self.output, *lines))

    def stage(self, **secrets):
        return self.service.stage('remote-env', {'host': 'server.example', 'port': '2222',
            'cwd': '/srv/project', 'known_hosts': '~/.ssh/known_hosts'},
            {'username_env': 'fixture-private-account', 'password_env': 'fixture-private-password', **secrets})

    def assert_hidden(self):
        for value in ('fixture-private-account', 'fixture-private-password'):
            self.assertNotIn(value, self.output.getvalue())
            self.assertNotIn(value, repr(self.configuration.snapshot()))
            path = self.root / '.fruitfly/config.yaml'
            if path.exists():
                self.assertNotIn(value, path.read_text())

    def test_enabling_remote_opens_wizard_and_saves_hidden_credentials_with_configuration(self):
        frontend = self.frontend('@Environment', 'down', 'space',
            'server.example', '2222', '/srv/project', '', '@Stage settings', 'back', 'back', '@Save and start')
        result = frontend.run(configure=True)
        self.assertTrue(result.start)
        self.assertTrue(result.saved)
        text = self.output.getvalue()
        self.assertIn('Set up Remote environment · Step 1 of 6', text)
        self.assertIn('Step 6 of 6', text)
        self.assertIn('fingerprint', text)
        self.assertIn('Account: entered (value hidden)', text)
        self.assertIn('Password: entered (value hidden)', text)
        self.assertNotIn('SSH requires', text)
        path = self.root / '.fruitfly/secrets.env'
        self.assertEqual('fixture-private-account', load_env(path)['FRUITFLY_SSH_USERNAME'])
        self.assertEqual('fixture-private-password', load_env(path)['FRUITFLY_SSH_PASSWORD'])
        self.assertEqual(0o600, path.stat().st_mode & 0o777)
        self.assertEqual('fixture-private-password', self.factory.environment['FRUITFLY_SSH_PASSWORD'])
        enabled = {m.mechanism_id for m in self.configuration.profile().mechanisms if m.enabled}
        self.assertIn('remote-env', enabled)
        self.assertNotIn('local-env', enabled)
        self.assert_hidden()

    def test_starting_existing_remote_configuration_with_missing_secrets_guides_repair(self):
        self.factory.environment.update(FRUITFLY_SSH_USERNAME='fixture-private-account',
                                        FRUITFLY_SSH_PASSWORD='fixture-private-password')
        self.configuration.set_mechanism('remote-env', enabled=True)
        self.configuration.set_parameter('remote-env', 'host', 'server.example')
        self.configuration.save()
        self.factory.environment.pop('FRUITFLY_SSH_USERNAME')
        self.factory.environment.pop('FRUITFLY_SSH_PASSWORD')
        snapshot = self.configuration.snapshot()
        self.assertFalse(snapshot.ready)
        self.assertIn('Set up…', ' '.join(snapshot.warnings))
        frontend = self.frontend('', '', '', '', '@Stage settings', '@Save and start')
        with patch('fruitfly_agent.lab.environment.methods.remote.SshEnv.start', side_effect=AssertionError('setup made a connection')):
            result = frontend.run()
        self.assertTrue(result.start)
        self.assertTrue(result.saved)
        self.assertTrue(self.configuration.snapshot().ready)
        self.assert_hidden()

    def test_cancel_at_field_secret_review_or_discard_keeps_original_environment(self):
        scenarios = (
            (('@Environment', 'down', 'space', '/cancel', 'back', 'q'), ''),
            (('@Environment', 'down', 'space', 'server.example', '', '', '',
              'back', 'q'), '/cancel\n'),
            (('@Environment', 'down', 'space', 'server.example', '', '', '',
              '@Cancel', 'back', 'q'), 'fixture-private-account\nfixture-private-password\n'),
            (('@Environment', 'down', 'space', 'server.example', '', '', '',
              '@Stage settings', 'back', 'q'), 'fixture-private-account\nfixture-private-password\n'),
        )
        for lines, secrets in scenarios:
            with self.subTest(lines=lines):
                self.output = io.StringIO()
                self.assertFalse(self.frontend(*lines, secrets=secrets).run(configure=True).start)
                self.assertEqual(self.initial_changed, self.configuration.changed)
                self.assertTrue(next(m for m in self.configuration.profile().mechanisms if m.mechanism_id == 'local-env').enabled)
                self.assertFalse((self.root / '.fruitfly/secrets.env').exists())
                self.assertFalse((self.root / '.fruitfly/config.yaml').exists())
                self.assertNotIn('FRUITFLY_SSH_PASSWORD', self.factory.environment)
                self.assert_hidden()

    def test_invalid_fields_and_missing_secrets_retry_without_echo_or_partial_stage(self):
        frontend = self.frontend('server.example', '0', '2222', '/srv/project', '', '@Stage settings',
            secrets='\nfixture-private-account\n\nfixture-private-password\n')
        self.assertTrue(run_mechanism_setup(frontend._model_form(), self.service, 'remote-env'))
        self.assertIn('Invalid SSH port', self.output.getvalue())
        self.assertIn('Account is missing', self.output.getvalue())
        self.assertIn('Password is missing', self.output.getvalue())
        self.assertTrue(self.configuration.changed)
        self.assertFalse((self.root / '.fruitfly/secrets.env').exists())
        self.assert_hidden()

    def test_blank_reuses_existing_secrets_and_explicit_setup_remains_available(self):
        self.stage()
        self.configuration.save()
        original = (self.root / '.fruitfly/secrets.env').read_bytes()
        self.output = io.StringIO()
        frontend = self.frontend('@Environment', '@Remote environment', '@Set up…',
            '', '', '', '', '@Stage settings', 'back', 'back', 'back', '@Save and start', secrets='\n\n')
        self.assertTrue(frontend.run(configure=True).start)
        self.assertEqual(original, (self.root / '.fruitfly/secrets.env').read_bytes())
        self.assertIn('Account: reused', self.output.getvalue())
        self.assert_hidden()

    def test_rechecking_complete_staged_settings_skips_wizard(self):
        self.stage()
        parameters = next(m.parameters for m in self.configuration.profile().mechanisms if m.mechanism_id == 'remote-env')
        frontend = self.frontend('@Environment', 'down', 'space', 'space',
            'back', 'back', '@Save and start', secrets='')
        with patch('fruitfly_agent.interactive.terminal.features.configuration.menu.run_mechanism_setup',
                   side_effect=AssertionError('complete settings reopened setup')):
            self.assertTrue(frontend.run(configure=True).saved)
        remote = next(m for m in self.configuration.profile().mechanisms if m.mechanism_id == 'remote-env')
        self.assertTrue(remote.enabled)
        self.assertEqual(parameters, remote.parameters)
        self.assert_hidden()

    def test_saved_remote_settings_survive_switch_to_local_and_new_process_selection(self):
        self.stage()
        self.configuration.save()
        secret_path = self.root / '.fruitfly/secrets.env'
        saved_secrets = secret_path.read_bytes()
        self.configuration.set_mechanism('local-env', enabled=True)
        self.configuration.save()
        # Recreate the host with only persisted credentials, as CLI startup does.
        self.factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user',
            environment={**load_env(secret_path), 'TEST_API_KEY': 'fixture-model-key'})
        self.configuration = self.factory.configuration
        self.service = self.configuration.mechanism_setup
        self.output = io.StringIO()
        frontend = self.frontend('@Environment', 'down', 'space',
            'back', 'back', '@Save and start', secrets='')
        with patch('fruitfly_agent.interactive.terminal.features.configuration.menu.run_mechanism_setup',
                   side_effect=AssertionError('saved settings reopened setup')):
            self.assertTrue(frontend.run(configure=True).saved)
        remote = next(m for m in self.configuration.profile().mechanisms if m.mechanism_id == 'remote-env')
        self.assertTrue(remote.enabled)
        self.assertEqual('server.example', remote.parameters['host'])
        self.assertEqual(2222, remote.parameters['port'])
        self.assertEqual('/srv/project', remote.parameters['cwd'])
        self.assertEqual(saved_secrets, secret_path.read_bytes())
        self.assertNotIn('Set up Remote environment · Step', self.output.getvalue())
        self.assert_hidden()

    def test_rechecking_with_a_missing_credential_still_opens_setup(self):
        self.stage()
        self.configuration.save()
        self.configuration.set_mechanism('local-env', enabled=True)
        self.factory.environment.pop('FRUITFLY_SSH_PASSWORD')
        frontend = self.frontend('@Environment', 'down', 'space',
            '', '', '', '', '@Stage settings', 'back', 'back', '@Save and start',
            secrets='\nfixture-private-password\n')
        self.assertTrue(frontend.run(configure=True).saved)
        self.assertIn('Set up Remote environment · Step', self.output.getvalue())
        self.assert_hidden()

    def test_shared_model_and_remote_credentials_are_saved_together_with_unrelated_content(self):
        secret_path = self.root / '.fruitfly/secrets.env'
        secret_path.parent.mkdir(exist_ok=True)
        secret_path.write_text('# Preserve me\nUNRELATED=value\n')
        self.configuration.model_setup.stage_credential('offline', '')
        self.configuration.model_setup.stage('openai', dict(profile='new', model='fixture', base_url='',
            context_window='8192', max_output_tokens='1024', api_key_env='NEW_KEY'), 'fixture-new-model-key')
        self.stage()
        self.configuration.save()
        self.assertTrue(secret_path.read_text().startswith('# Preserve me\nUNRELATED=value\n'))
        self.assertEqual({'UNRELATED', 'NEW_KEY', 'FRUITFLY_SSH_USERNAME', 'FRUITFLY_SSH_PASSWORD'}, set(load_env(secret_path)))
        self.assert_hidden()

    def test_failed_save_rolls_back_and_keeps_credentials_staged_for_retry(self):
        self.stage()
        with patch('fruitfly_agent.runtime_spec.profiles.save_harness_config', side_effect=OSError('fixture save failure')):
            with self.assertRaises(OSError):
                self.configuration.save()
        self.assertFalse((self.root / '.fruitfly/secrets.env').exists())
        self.assertNotIn('FRUITFLY_SSH_PASSWORD', self.factory.environment)
        self.assertTrue(self.configuration.changed)
        self.configuration.save()
        self.assertEqual('fixture-private-password', load_env(self.root / '.fruitfly/secrets.env')['FRUITFLY_SSH_PASSWORD'])

    def test_invalid_secret_never_stages_settings_and_symlink_destination_is_rejected(self):
        original = self.configuration.profile()
        for value in ('bad\nsecret', ' leading', 'trailing '):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.stage(password_env=value)
            self.assertEqual(original, self.configuration.profile())
            self.assertEqual(self.initial_changed, self.configuration.changed)
        self.stage()
        target = self.root / 'untouched'
        target.write_text('UNRELATED=value\n')
        path = self.root / '.fruitfly/secrets.env'
        path.parent.mkdir(exist_ok=True)
        path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.configuration.save()
        self.assertEqual('UNRELATED=value\n', target.read_text())

    def test_incomplete_configuration_can_be_saved_but_not_applied(self):
        self.configuration.set_mechanism('remote-env', enabled=True)
        self.assertTrue(self.frontend('@Configuration issues', 'back', 'back', '@Save and return').run_for_startup().saved)
        self.assertFalse(self.configuration.snapshot().ready)
        self.assertIn('Remote environment: missing', self.output.getvalue())
        with self.assertRaisesRegex(ValueError, 'Remote environment.*Set up…'):
            self.configuration.prepare_application(self.factory.environment)

    def test_inactive_fetch_setup_does_not_block_current_save_or_application_preparation(self):
        from dataclasses import replace
        from fruitfly_agent.run.configuration.profile import load_harness_config

        self.configuration.set_mechanism('web-fetch-tool', enabled=True)
        self.configuration.save()
        current = self.configuration.profile()
        unused = replace(current, profile_id='unused', mechanisms=tuple(
            replace(item, parameters={**item.parameters, 'backend': 'deepseek'})
            if item.mechanism_id == 'web-fetch-tool' else item for item in current.mechanisms))
        self.configuration.stage_profile(unused)
        self.assertTrue(self.configuration.snapshot().ready)
        self.assertEqual(self.service.issues('web-fetch-tool', unused), ('API key',))
        result = self.frontend('back', '@Save and return', 'q', '@Discard changes').run_for_startup()
        self.assertTrue(result.saved, self.output.getvalue())
        self.assertNotIn('Could not save configuration', self.output.getvalue())
        saved = load_harness_config(self.configuration.config_path)
        inactive_fetch = next(item for item in saved.profiles['unused'].mechanisms
                              if item.mechanism_id == 'web-fetch-tool')
        self.assertEqual(inactive_fetch.parameters['backend'], 'deepseek')
        self.assertFalse((self.root / '.fruitfly/secrets.env').exists())
        self.configuration.set_parameter('web-fetch-tool', 'cache_ttl_seconds', '120')
        prepared = self.configuration.prepare_application(self.factory.environment)
        self.assertEqual(prepared.selection.profile.profile_id, current.profile_id)
        self.configuration.select_profile('unused')
        self.assertFalse(self.configuration.snapshot().ready)
        with self.assertRaisesRegex(ValueError, 'Fetch web content.*API key.*Set up…'):
            self.configuration.prepare_application(self.factory.environment)

    def test_inactive_profile_still_rejects_invalid_component_parameters(self):
        from dataclasses import replace
        from fruitfly_agent.lab.catalog import MechanismSelection

        current = self.configuration.profile()
        self.configuration.stage_profile(replace(current, profile_id='unused', mechanisms=(
            *current.mechanisms, MechanismSelection('web-fetch-tool', parameters={'backend': 'unknown'}))))
        with self.assertRaises(ValueError):
            self.configuration.save()
        self.assertFalse(self.configuration.config_path.exists())


    def test_return_with_draft_keeps_completed_edit_without_writing(self):
        self.configuration.set_mechanism('web-fetch-tool', enabled=True)
        result = self.frontend('@Review changes', 'back', 'back', '@Return with draft').run_for_startup()
        self.assertFalse(result.saved)
        self.assertTrue(self.configuration.changed)
        self.assertFalse(self.configuration.config_path.exists())
        self.assertIn('Updated profile', self.output.getvalue())
