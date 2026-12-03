"""SSH selection, secret boundaries and Application lifecycle without network."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fruitfly_agent.core.session import Session
from fruitfly_agent.interactive import AgentApplication
from fruitfly_agent.interactive.contracts.commands import InteractiveCommand
from fruitfly_agent.interactive.interaction.commands import CommandRouter
from fruitfly_agent.interactive.terminal.rendering.welcome import render_welcome
from fruitfly_agent.lab.catalog import builtin_catalog, MechanismSelection
from fruitfly_agent.lab.environment.methods.remote import SshEnv
from fruitfly_agent.run import build_runtime
from fruitfly_agent.run.adapters.runtime import describe_runtime
from fruitfly_agent.run.application import RunApplicationFactory, record_session_manifest
from fruitfly_agent.run.configuration import HarnessProfile, load_harness_config
from tests.support.faux_provider import FauxProvider
from tests.support.run import _write_catalog
from tests.support.ssh import SftpFixture


class SshRunTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        _write_catalog(self.root / '.fruitfly/models.yaml', {'offline': 'offline-model'})
        self.registry = Mock()
        self.registry.create.return_value = FauxProvider()
        self.secrets = {'FRUITFLY_SSH_USERNAME': 'fixture-private-account',
                        'FRUITFLY_SSH_PASSWORD': 'fixture-private-password',
                        'TEST_API_KEY': 'fixture-model-secret'}

    def factory(self):
        factory = RunApplicationFactory(cwd=self.root, user_root=(self.root) / '.fruitfly-user', environment=self.secrets, provider_registry=self.registry, use_project_instructions=True)
        factory.configuration.set_mechanism('working-memory-reduction', enabled=False)
        factory.configuration.set_mechanism('remote-env', enabled=True)
        factory.configuration.set_parameter('remote-env', 'host', 'server.example')
        factory.configuration.set_parameter('remote-env', 'port', '2222')
        factory.configuration.set_parameter('remote-env', 'cwd', '/srv/project')
        factory.configuration.save()
        factory.reload_configuration()
        return factory

    async def test_remote_directory_switch_loads_remote_guidance_and_isolates_sessions(self):
        from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths

        server = self.root / 'server'
        first_directory = server / 'srv/project'
        second_directory = server / 'srv/other'
        first_directory.mkdir(parents=True)
        second_directory.mkdir(parents=True)
        (second_directory / 'AGENTS.md').write_text('Only use the other workspace.')
        remote_skill = second_directory / '.agents/skills/remote-example'
        remote_skill.mkdir(parents=True)
        (remote_skill / 'SKILL.md').write_text('---\nname: remote-example\ndescription: Use the remote fixture procedure.\n---\nRemote body.')
        local_skill = self.root / '.agents/skills/local-example'
        local_skill.mkdir(parents=True)
        (local_skill / 'SKILL.md').write_text('---\nname: local-example\ndescription: Local fixture must stay isolated.\n---\nLocal body.')

        (self.root / 'AGENTS.md').write_text('Local-only guidance.')
        initial = self.factory()
        paths = DailyConfigurationPaths.resolve(self.root, str(initial.selection.config_path), personal_root=self.root / 'personal')
        provider = self.registry.create.return_value
        app = AgentApplication(initial)
        self.addAsyncCleanup(app.close)

        def connect(_backend):
            client = Mock()
            client.get_transport.return_value.get_remote_server_key.return_value.asbytes.return_value = b'fixture-key'
            return client, SftpFixture(server)

        with patch.object(SshEnv, '_connect', connect):
            await app.start()
            binding = await app.resolve_execution_workspace('../other')
            self.assertEqual('/srv/other', binding.directory)
            remote_paths = paths.remote(self.root, binding.identity)
            replacement = RunApplicationFactory(cwd=self.root, environment=self.secrets,
                provider_registry=self.registry, daily_paths=remote_paths, execution_workspace=binding,
                user_root=remote_paths.workspace_memory_host, use_project_instructions=True)
            await app.replace_factory(replacement, preserve_session=False)
            self.assertEqual('/srv/other', app.status.execution_environment.working_directory)
            self.assertTrue(Path(app.status.session_path).is_relative_to(remote_paths.workspace_state / 'sessions'))
            provider.respond_text('Ready.')
            await app.submit('Start.')
            self.assertIn('Only use the other workspace.', provider.calls[-1]['system_prompt'])
            self.assertNotIn('Local-only guidance.', provider.calls[-1]['system_prompt'])
            self.assertIn('remote-example', provider.calls[-1]['system_prompt'])
            self.assertNotIn('local-example', provider.calls[-1]['system_prompt'])
            saved = app.status.session_path
            (second_directory / 'AGENTS.md').write_text('Revised remote guidance.')
            await app.rebuild()
            await app.resume(saved)
            provider.respond_text('Ready again.')
            await app.submit('Continue.')
            self.assertIn('Revised remote guidance.', provider.calls[-1]['system_prompt'])

    async def test_configuration_menu_switches_environment_and_persists_only_secret_names(self):
        factory = self.factory()
        snapshot = factory.configuration.snapshot()
        self.assertTrue(snapshot.ready, snapshot.warnings)
        views = {item.mechanism_id: item for item in snapshot.mechanisms}
        self.assertEqual('Local environment', views['local-env'].label)
        self.assertEqual('Remote environment', views['remote-env'].label)
        self.assertIn('SSH', views['remote-env'].description)
        profile = factory.configuration.profile()
        enabled = {m.mechanism_id for m in profile.mechanisms if m.enabled}
        self.assertIn('remote-env', enabled)
        self.assertTrue({'read-tool', 'write-tool', 'edit-tool', 'bash-tool'} <= enabled)
        self.assertFalse({'local-env', 'ipython-tool'} & enabled)
        factory.configuration.save()
        text = (self.root / '.fruitfly/config.yaml').read_text()
        for secret in self.secrets.values():
            self.assertNotIn(secret, text)
        component_text = '\n'.join(path.read_text() for path in (self.root / '.fruitfly/components').rglob('*.yaml'))
        for secret in self.secrets.values():
            self.assertNotIn(secret, component_text)
        for name in ('FRUITFLY_SSH_USERNAME', 'FRUITFLY_SSH_PASSWORD'):
            self.assertIn(name, component_text)
        saved = load_harness_config(self.root / '.fruitfly/config.yaml').select()
        remote = next(m for m in saved.mechanisms if m.mechanism_id == 'remote-env')
        self.assertEqual(2222, remote.parameters['port'])
        self.assertEqual('/srv/project', remote.parameters['cwd'])
        factory.configuration.set_mechanism('local-env', enabled=True)
        enabled = {m.mechanism_id for m in factory.configuration.profile().mechanisms if m.enabled}
        self.assertIn('local-env', enabled)
        self.assertNotIn('remote-env', enabled)

    async def test_environment_display_tracks_activation_and_retains_previous_target_on_failure(self):
        factory = self.factory()
        app = AgentApplication(factory)
        self.addAsyncCleanup(app.close)
        server = self.root / 'server-fixture'
        (server / 'srv/project').mkdir(parents=True)
        def connect(backend):
            if backend.config.host == 'unavailable.example':
                raise OSError('fixture startup failed')
            return Mock(), SftpFixture(server)
        def display():
            status = app.status
            self.assertEqual(str(self.root.resolve()), status.working_directory)
            return '\n'.join((render_welcome(status, columns=100, terminal_ui=True, color=False),
                CommandRouter().execute(InteractiveCommand('lab'), app).text,
                CommandRouter().execute(InteractiveCommand('status'), app).text))
        with patch.object(SshEnv, '_connect', autospec=True, side_effect=connect) as connection:
            await app.start()
            initial = app.status.execution_environment
            self.assertEqual('Remote SSH', initial.label)
            self.assertEqual('server.example:2222', initial.server)
            self.assertEqual('/srv/project', initial.working_directory)
            for token in (str(self.root.resolve()), 'server.example:2222', '/srv/project', 'Remote SSH'):
                self.assertGreaterEqual(display().count(token), 3)
            for secret in self.secrets.values():
                self.assertNotIn(secret, display())
            self.assertEqual(1, connection.call_count, 'inspection must not reconnect')
            factory.configuration.set_parameter('remote-env', 'host', 'unavailable.example')
            self.assertEqual(initial, app.status.execution_environment, 'a draft is not active')
            factory.configuration.save()
            self.assertEqual(initial, app.status.execution_environment, 'saving alone does not activate')
            with self.assertRaisesRegex(RuntimeError, 'SSH connection failed'):
                await app.apply_configuration()
            self.assertEqual(initial, app.status.execution_environment)
            self.assertNotIn('unavailable.example', display())
            factory.configuration.set_parameter('remote-env', 'host', 'replacement.example')
            factory.configuration.save()
            await app.apply_configuration()
            self.assertEqual('replacement.example:2222', app.status.execution_environment.server)
            self.assertNotIn('server.example', display())
            factory.configuration.set_mechanism('local-env', enabled=True)
            factory.configuration.save()
            await app.apply_configuration()
            local = app.status.execution_environment
            self.assertEqual('Local', local.label)
            self.assertEqual(str(self.root.resolve()), local.working_directory)
            self.assertEqual('', local.server)
            self.assertNotIn('replacement.example', display())
            self.assertEqual([], self.registry.create.return_value.calls)

    async def test_assembly_is_offline_and_secret_rotation_does_not_serialize_credentials(self):
        profile = HarnessProfile('remote', str(self.root / '.fruitfly/models.yaml'), 'offline', (
            MechanismSelection('remote-env', parameters={'host': 'server.example', 'port': 2222}),
            MechanismSelection('read-tool'), MechanismSelection('bash-tool')))
        digests = []
        with patch.object(SshEnv, '_connect', side_effect=AssertionError('construction made SSH request')):
            for index, suffix in enumerate(('a', 'b')):
                environment = {name: value + suffix for name, value in self.secrets.items()}
                with Session(self.root / f'session-{index}.jsonl') as session:
                    runtime = build_runtime(profile, config_path=self.root / 'config.yaml', catalog=builtin_catalog(),
                        environment=environment, cwd=self.root, session=session, provider_registry=self.registry)
                    self.assertEqual('ssh-permissions-v1', runtime.manifest.permissions['implementation'])
                    self.assertEqual(2222, runtime.manifest.permissions['port'])
                    self.assertEqual('/srv/workspace', runtime.config.env.cwd)
                    _, details, _ = describe_runtime(runtime, builtin_catalog())
                    remote = next(item for item in details if item.mechanism_id == 'remote-env')
                    self.assertEqual('Remote environment', remote.label)
                    self.assertEqual('environment', remote.category)
                    record_session_manifest(session, runtime)
                    text = json.dumps(runtime.manifest.to_dict()) + session.path.read_text()
                    for secret in environment.values():
                        self.assertNotIn(secret, text)
                        self.assertNotIn(secret, runtime.config.system_prompt)
                    self.assertIn('FRUITFLY_SSH_USERNAME', text)
                    self.assertIn('FRUITFLY_SSH_PASSWORD', text)
                    digests.append(runtime.manifest.digest)
                    await runtime.components['remote-environment'].close()
        self.assertEqual(digests[0], digests[1])

    async def test_missing_secret_and_disabled_backend_make_no_connections(self):
        factory = self.factory()
        factory.environment.pop('FRUITFLY_SSH_PASSWORD')
        with patch.object(SshEnv, '_connect') as connect:
            app = AgentApplication(factory)
            self.addAsyncCleanup(app.close)
            with self.assertRaisesRegex(ValueError, 'secret environment'):
                await app.start()
            connect.assert_not_called()
        factory.configuration.set_mechanism('remote-env', enabled=False)
        factory.configuration.set_mechanism('local-env', enabled=True)
        factory.configuration.save()
        factory.reload_configuration()
        with patch.object(SshEnv, '_connect') as connect:
            await app.start()
            connect.assert_not_called()
            await app.close()

    async def test_application_file_tools_use_remote_workspace_and_resume_opens_fresh_connection(self):
        server = self.root / 'server-fixture'
        server.mkdir()
        (server / 'srv/project').mkdir(parents=True)
        connections = []
        def connect(backend):
            sftp = SftpFixture(server)
            client = Mock()
            connections.append((client, sftp))
            return client, sftp
        factory = self.factory()
        factory.configuration.save()
        factory.reload_configuration()
        app = AgentApplication(factory)
        self.addAsyncCleanup(app.close)
        provider = self.registry.create.return_value
        path = self.root / '.fruitfly/sessions/remote.jsonl'
        with patch.object(SshEnv, '_connect', connect):
            await app.start(session_path=path)
            self.assertIn('Verified', await app.check_execution_environment())
            self.assertIn('Verified', app.status.execution_environment_observation)
            self.assertEqual(1, len(connections), 'the check must use the current SSH connection')
            provider.respond_tool_call('write', {'path': 'hello.txt', 'content': 'remote hello'})
            provider.respond_tool_call('edit', {'path': 'hello.txt', 'edits': [{'oldText': 'hello', 'newText': 'world'}]})
            provider.respond_tool_call('read', {'path': 'hello.txt'})
            provider.respond_text('Done')
            result = await app.submit('Write, edit and read the remote file.')
            self.assertFalse(result.is_error)
            messages = [m for m in result.messages if m.role == 'toolResult']
            self.assertEqual(3, len(messages))
            self.assertTrue(all(not m.is_error for m in messages), [m.text for m in messages])
            self.assertEqual('remote world', messages[-1].text)
            self.assertEqual('remote world', (server / 'srv/project/hello.txt').read_text())
            self.assertFalse((self.root / 'hello.txt').exists())
            await app.close()
            factory.configuration.set_parameter('remote-env', 'host', 'resumed.example')
            factory.configuration.set_parameter('remote-env', 'port', '2223')
            factory.configuration.set_parameter('remote-env', 'cwd', '/srv/resumed')
            (server / 'srv/resumed').mkdir()
            factory.configuration.save()
            factory.reload_configuration()
            await app.start(resume=True, session_path=path)
            self.assertEqual('resumed.example:2223', app.status.execution_environment.server)
            self.assertEqual('/srv/resumed', app.status.execution_environment.working_directory)
            self.assertEqual(str(self.root.resolve()), app.status.working_directory)
            self.assertEqual(2, len(connections))
            await app.close()
        for client, sftp in connections:
            client.close.assert_called_once()
            self.assertTrue(sftp.closed)
        for secret in self.secrets.values():
            self.assertNotIn(secret, path.read_text())

    async def test_skill_assets_and_script_are_prepared_in_active_remote_workspace(self):
        factory = self.factory()
        factory.configuration.save()
        factory.reload_configuration()
        server = self.root / 'remote-files'
        (server / 'srv/project').mkdir(parents=True)
        source = self.root / 'remote-example'
        (source / 'scripts').mkdir(parents=True)
        (source / 'assets').mkdir()
        (source / 'SKILL.md').write_text('---\nname: remote-example\ndescription: Use in remote fixture\n---\nBody')
        (source / 'scripts/check.py').write_text('print("offline")\n')
        (source / 'assets/input.bin').write_bytes(b'\x00asset\xff')
        provider = self.registry.create.return_value
        app = AgentApplication(factory)
        self.addAsyncCleanup(app.close)
        with patch.object(SshEnv, '_connect', return_value=(Mock(), SftpFixture(server))):
            await app.start()
            preview = await app.retained_action(str(source.resolve()), 'install-skill')
            await app.retained_action(str(source.resolve()), 'install-skill:' + preview.split()[-1])
            provider.respond_text('Ready.')
            await app.submit('Review the installed Skill.')
            if app._maintenance_task is not None:
                await app._maintenance_task
            prepared = await app.retained_action('remote-example', 'prepare-skill')
        location = server / prepared.split(' at ', 1)[1].lstrip('/')
        self.assertEqual(b'\x00asset\xff', (location / 'assets/input.bin').read_bytes())
        self.assertEqual('print("offline")\n', (location / 'scripts/check.py').read_text())

    async def test_owned_backend_is_closed_when_later_assembly_or_startup_fails(self):
        for failure in ('assembly', 'startup'):
            with self.subTest(failure=failure):
                factory = self.factory()
                app = AgentApplication(factory)
                created = []
                original_init = SshEnv.__init__
                def capture(backend, *args, **kwargs):
                    original_init(backend, *args, **kwargs)
                    created.append(backend)
                self.addAsyncCleanup(app.close)
                with patch.object(SshEnv, '__init__', capture), patch.object(SshEnv, '_connect', side_effect=OSError('fixture-private-password')) as connect:
                    if failure == 'assembly':
                        with patch('fruitfly_agent.lab.tools.registration.create_read_tool', side_effect=ValueError('fixture assembly failure')):
                            with self.assertRaisesRegex(ValueError, 'assembly failure'):
                                await app.start()
                        connect.assert_not_called()
                    else:
                        with self.assertRaisesRegex(RuntimeError, 'SSH connection failed'):
                            await app.start()
                self.assertEqual(1, len(created))
                self.assertTrue(created[0]._closed)
                self.assertEqual('', created[0]._password)

    async def test_documented_template_parses_and_resolves_offline(self):
        template = Path(__file__).resolve().parents[2] / 'examples/configuration/ssh.example.yaml'
        profile = load_harness_config(template).select()
        resolved = builtin_catalog().resolve(profile.mechanisms)
        self.assertEqual({'remote-env', 'read-tool', 'write-tool', 'edit-tool', 'bash-tool'},
                         {item.definition.descriptor.mechanism_id for item in resolved})
        ignore = (template.parents[2] / '.gitignore').read_text().splitlines()
        self.assertTrue({'.fruitfly/', '.env', '.env.*', 'secrets.env'} <= set(ignore))
