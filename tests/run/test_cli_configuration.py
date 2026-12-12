"""Cli configuration behavior and failure contracts."""
from __future__ import annotations
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.interactive import InteractiveSession, RuntimeHandle
from fruitfly_agent.run.application import RunApplicationFactory
from fruitfly_agent.run import cli
from tests.support.faux_provider import FauxProvider
from tests.support.run import _write_catalog, _args
from tests.support.configuration import MockConfiguration
from tests.support.terminal import TtyStringIO
from fruitfly_agent.interactive.contracts.startup import ConfigurationEditResult


class CliRunTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = home
        self.enterContext(patch.object(Path, 'home', return_value=home))

    async def test_tty_attempts_start_once_and_requires_explicit_action_after_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_catalog(self.home / '.fruitfly/models.yaml', {'only': 'offline-model'})
            _write_catalog(Path(tmp) / '.fruitfly/models.yaml', {'only': 'offline-model'})
            factory = RunApplicationFactory(cwd=Path(tmp), environment={'TEST_API_KEY': 'offline-fixture'},
                allow_incomplete=True)
            panel = Mock()
            panel.run.return_value = 'exit'
            async def wait(task, **kwargs):
                await task
                return True
            panel.wait_for_start.side_effect = wait
            from unittest.mock import AsyncMock
            start = AsyncMock(side_effect=OSError('fixture connection unavailable'))
            with patch.dict(os.environ, {}, clear=True), patch.object(cli, 'RunApplicationFactory', return_value=factory), patch.object(
                    cli, 'TerminalStartupFrontend', return_value=panel), patch.object(cli.AgentApplication, 'start', start), patch(
                    'sys.stdin', TtyStringIO()), contextlib.redirect_stdout(TtyStringIO()):
                self.assertEqual(await cli.run_cli(_args(cwd=tmp)), 0)
            start.assert_awaited_once()
            panel.run.assert_called_once()
            self.assertIn('fixture connection unavailable', panel.run.call_args.kwargs['notice'])

    async def test_configure_flag_suppresses_tty_automatic_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_catalog(self.home / '.fruitfly/models.yaml', {'only': 'offline-model'})
            _write_catalog(Path(tmp) / '.fruitfly/models.yaml', {'only': 'offline-model'})
            factory = RunApplicationFactory(cwd=Path(tmp), environment={'TEST_API_KEY': 'offline-fixture'},
                allow_incomplete=True)
            panel = Mock()
            panel.run.return_value = 'exit'
            editor = Mock()
            editor.run_for_startup.return_value = ConfigurationEditResult()
            with patch.dict(os.environ, {}, clear=True), patch.object(cli, 'RunApplicationFactory', return_value=factory), patch.object(
                    cli, 'TerminalStartupFrontend', return_value=panel), patch.object(cli, 'TerminalConfigurationFrontend', return_value=editor), patch.object(
                    cli, 'AgentApplication') as application, patch('sys.stdin', TtyStringIO()), contextlib.redirect_stdout(TtyStringIO()):
                self.assertEqual(await cli.run_cli(_args(cwd=tmp, configure=True)), 0)
            editor.run_for_startup.assert_called_once()
            application.assert_not_called()
            panel.run.assert_called_once()

    async def test_cwd_selects_env_file_and_process_values_take_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (self.home / ".fruitfly").mkdir()
            (self.home / ".fruitfly/secrets.env").write_text("TEST_SETTING=file\nFILE_ONLY=present\n", encoding="utf-8")
            launch = root / "launch"
            launch.mkdir()
            (launch / ".env").write_text("TEST_SETTING=wrong-workspace\nFILE_ONLY=wrong\n", encoding="utf-8")
            setup = Mock()
            setup.run.return_value = 'exit'
            with patch.dict(os.environ, {"TEST_SETTING": "process"}, clear=True), patch.object(
                cli, "RunApplicationFactory"
            ) as factory, patch.object(cli, "TerminalStartupFrontend", return_value=setup), patch.object(
                Path, "cwd", return_value=launch
            ):
                factory.return_value.configuration.snapshot.return_value = MockConfiguration(model='offline').snapshot()
                self.assertEqual(await cli.run_cli(_args(cwd=tmp)), 0)
            self.assertEqual(factory.call_args.kwargs["cwd"], root.resolve())
            environment = factory.call_args.kwargs["environment"]
            self.assertEqual(environment.get("TEST_SETTING"), "process")
            self.assertEqual(environment.get("FILE_ONLY"), "present")

    async def test_incomplete_first_run_exits_without_creating_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_catalog(self.home / ".fruitfly/models.yaml", {"a": "model-a", "b": "model-b"})
            setup = Mock()
            setup.run.return_value = 'exit'
            with patch.object(cli, "load_env", return_value={}), patch.object(
                cli, "TerminalStartupFrontend", return_value=setup
            ), patch.object(cli, "AgentApplication") as application_type:
                code = await cli.run_cli(_args(cwd=tmp))

        self.assertEqual(code, 0)
        application_type.assert_not_called()

    async def test_complete_interactive_run_requires_start_before_welcome_without_model_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_catalog(self.home / '.fruitfly/models.yaml', {'only': 'model-a'})
            _write_catalog(root / 'home-fixture/.fruitfly/models.yaml', {'only': 'model-a'})
            provider = FauxProvider()
            registry = Mock()
            registry.create.return_value = provider
            output = io.StringIO()
            with patch.object(Path, 'home', return_value=root / 'home-fixture'), patch.dict(os.environ, {}, clear=True), patch.object(cli, 'load_env', return_value={'TEST_API_KEY': 'offline-fixture'}), patch(
                    'fruitfly_agent.run.runtime.assembly.default_registry', return_value=registry), patch.object(
                    cli, 'transient_screen', wraps=cli.transient_screen) as screen, patch(
                    'sys.stdin', io.StringIO('1\n/exit\n')), contextlib.redirect_stdout(output):
                self.assertEqual(await cli.run_cli(_args(cwd=tmp)), 0)
            screen.assert_called_once()
            self.assertLess(output.getvalue().index('Start session'), output.getvalue().index('FruitFlyAgent interactive'))
            self.assertIn('FruitFlyAgent interactive · model-a', output.getvalue())
            self.assertIn('/config', output.getvalue())
            for obsolete in ('Start new session', 'unsaved changes', '(next)'):
                self.assertNotIn(obsolete, output.getvalue())
            self.assertTrue((root / 'home-fixture/.fruitfly/config.yaml').is_file())
            self.assertEqual(provider.calls, [])

    async def test_configure_flag_opens_configuration_before_creating_a_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_catalog(Path(tmp) / '.fruitfly/models.yaml', {'only': 'model-a'})
            setup = Mock()
            setup.run_for_startup.return_value = ConfigurationEditResult()
            with patch.object(cli, 'load_env', return_value={}), patch.object(
                    cli, 'TerminalConfigurationFrontend', return_value=setup), patch.object(
                    cli, 'AgentApplication') as application, patch('sys.stdin', io.StringIO('q\n')):
                self.assertEqual(await cli.run_cli(_args(cwd=tmp, configure=True)), 0)
            setup.run_for_startup.assert_called_once_with()
            application.assert_not_called()

    async def test_configure_rejects_noninteractive_inputs_before_factory_creation(self):
        for values in ({'task': 'do work'}, {'image': ['image.png']}):
            with self.subTest(values=values), patch.object(cli, 'RunApplicationFactory') as factory, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(await cli.run_cli(_args(configure=True, **values)), 2)
                factory.assert_not_called()

    async def test_missing_model_key_allows_return_and_explicit_repair_cancellation_without_session(self):
        for explicit_repair in (False, True):
            with self.subTest(explicit_repair=explicit_repair), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _write_catalog(self.home / '.fruitfly/models.yaml', {'only': 'model-a'})
                output = io.StringIO()
                inputs = '2\n1\n3\n/cancel\nback\nq\nq\n' if explicit_repair else '2\nback\nq\nq\n'
                with patch.dict(os.environ, {}, clear=True), patch.object(cli, 'load_env', return_value={}), patch(
                        'sys.stdin', io.StringIO(inputs)), patch.object(cli, 'AgentApplication') as application, contextlib.redirect_stdout(output):
                    self.assertEqual(await cli.run_cli(_args(cwd=tmp)), 0)
                self.assertEqual('Set API key' in output.getvalue(), explicit_repair)
                self.assertGreaterEqual(output.getvalue().count('Status: Configuration needs attention'), 2)
                application.assert_not_called()
                self.assertFalse((root / '.fruitfly/config.yaml').exists())
                self.assertFalse((root / '.fruitfly/secrets.env').exists())
                self.assertFalse((root / '.fruitfly/sessions').exists())

    async def test_invalid_configuration_reports_its_path_without_overwriting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.home / '.fruitfly/config.yaml'
            path.parent.mkdir()
            body = 'unexpected: true\n'
            path.write_text(body)
            output = io.StringIO()
            with patch.object(cli, 'AgentApplication') as application, patch.object(
                    cli, 'TerminalConfigurationFrontend') as frontend, patch(
                    'sys.stdin', io.StringIO('q\n')), contextlib.redirect_stdout(output):
                self.assertEqual(await cli.run_cli(_args(cwd=tmp)), 2)
            self.assertIn(str(path.resolve()), output.getvalue().replace('\n', ''))
            self.assertIn('Reload configuration', output.getvalue())
            self.assertEqual(path.read_text(), body)
            application.assert_not_called()
            frontend.assert_not_called()

    async def test_recovery_reload_reopens_startup_without_constructing_application(self):
        from tests.support.run import _write_catalog

        path = self.home / '.fruitfly/config.yaml'
        path.parent.mkdir()
        path.write_text('unexpected: true\n')
        _write_catalog(path.with_name('models.yaml'), {'offline': 'offline-model'})

        class RepairInput(io.StringIO):
            def readline(self, *args, **kwargs):
                line = super().readline(*args, **kwargs)
                if line == '1\n':
                    path.write_text('default_profile: daily\nprofiles:\n  daily:\n'
                                    '    models: {roles: {executor: offline}}\n')
                return line

        output = io.StringIO()
        with patch.object(cli, 'AgentApplication') as application, patch(
                'sys.stdin', RepairInput('1\nq\n')), contextlib.redirect_stdout(output):
            self.assertEqual(await cli.run_cli(_args(cwd=str(self.home))), 0)
        self.assertIn('Reload configuration', output.getvalue())
        self.assertIn('Model: offline', output.getvalue())
        application.assert_not_called()

    async def test_startup_save_failure_returns_to_panel_without_creating_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_catalog(self.home / '.fruitfly/models.yaml', {'only': 'model-a'})
            _write_catalog(root / '.fruitfly/models.yaml', {'only': 'model-a'})
            factory = RunApplicationFactory(cwd=root, user_root=(root) / '.fruitfly-user', environment={'TEST_API_KEY': 'offline-fixture'}, allow_incomplete=True)
            output = io.StringIO()
            with patch.object(cli, 'RunApplicationFactory', return_value=factory), patch.object(
                    factory.configuration, 'save', side_effect=OSError('fixture write failed')), patch.object(
                    cli, 'AgentApplication') as application, patch.object(
                    cli, 'transient_screen', wraps=cli.transient_screen), patch('sys.stdin', io.StringIO('1\nq\n')), contextlib.redirect_stdout(output):
                self.assertEqual(await cli.run_cli(_args(cwd=tmp)), 0)
            self.assertIn('fixture write failed', output.getvalue())
            self.assertTrue(factory.configuration.changed)
            application.assert_not_called()
            self.assertFalse((root / '.fruitfly/sessions').exists())

    async def test_confirmed_runtime_configuration_rebuilds_a_fresh_session(self) -> None:
        captured_paths: list[str] = []

        class FakeFrontend:
            def __init__(self, app, *, bindings) -> None:
                assert callable(bindings.clipboard_image)
                self.app = app
                captured_paths.append(app.status.session_path)

            async def run(self) -> int:
                await self.app.rebuild()
                captured_paths.append(self.app.status.session_path)
                return 0

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            configuration = Mock()
            configuration.snapshot.return_value = MockConfiguration(model='offline').snapshot()

            class FakeFactory:
                def __init__(self) -> None:
                    self.configuration = configuration
                    self.catalog = Mock()
                    self.tool_service_startup_approval = None
                    self.opens = 0
                    self.reloads = 0

                async def open(self, *, resume, session_path):
                    self.opens += 1
                    path = session_path or self.new_session_path()
                    session = InteractiveSession(
                        AgentLoopConfig(provider=FauxProvider(), model="offline"),
                        session_path=path,
                    )
                    return RuntimeHandle(session, {"digest": str(self.opens)})

                def reload_configuration(self):
                    self.reloads += 1

                def new_session_path(self):
                    return root / f"session-{self.opens + 1}.jsonl"

            factory = FakeFactory()

            startup = Mock()
            startup.run.return_value = 'start'
            async def wait(task, **kwargs):
                await task
                return True
            startup.wait_for_start.side_effect = wait
            with patch.object(cli, "load_env", return_value={}), patch.object(
                cli, "RunApplicationFactory", return_value=factory
            ), patch.object(
                cli, "TerminalStartupFrontend", return_value=startup
            ), patch.object(cli, "TerminalFrontend", FakeFrontend):
                code = await cli.run_cli(_args(cwd=tmp))

        self.assertEqual(code, 0)
        self.assertEqual(factory.opens, 2)
        self.assertEqual(factory.reloads, 1)
        self.assertEqual(len(captured_paths), 2)
        self.assertNotEqual(captured_paths[0], captured_paths[1])

    async def test_first_run_with_damaged_model_catalog_keeps_offline_panel_available(self):
        path = self.home / '.fruitfly/models.yaml'
        path.parent.mkdir()
        text = 'models: {}\n  misplaced: {model: private-source-value}\n'
        path.write_text(text)
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), patch.object(cli, 'AgentApplication') as application, patch(
                'sys.stdin', io.StringIO('2\n1\nback\nq\nq\n')), contextlib.redirect_stdout(output):
            self.assertEqual(await cli.run_cli(_args(cwd=str(self.home))), 0)
        self.assertIn('Configuration needs attention', output.getvalue())
        self.assertIn(str(path), output.getvalue())
        self.assertIn('Could not configure models', output.getvalue())
        self.assertNotIn('private-source-value', output.getvalue())
        self.assertEqual(path.read_text(), text)
        self.assertFalse(path.with_name('config.yaml').exists())
        application.assert_not_called()
