"""Session shortcuts preserve drafts and route lifecycle changes through the host."""
from contextlib import nullcontext
from dataclasses import replace
import io
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fruitfly_agent.interactive.contracts.commands import InteractiveCommand
from fruitfly_agent.interactive.contracts.models import InteractiveStatus
from fruitfly_agent.interactive.terminal.features.configuration.model_command import model_handler
from fruitfly_agent.interactive.terminal.features.new_session import new_session_handler
from tests.support.configuration import MockConfiguration
from tests.support.terminal import ScriptedLines
from tests.support.terminal_process import TerminalProcess


class SessionCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.configuration = MockConfiguration(model='offline')
        self.status = InteractiveStatus('model-id', '/workspace', 'old.jsonl', 4, (), (), model_profile='offline')
        self.apply = AsyncMock()
        self.rebuild = AsyncMock()
        self.welcome = Mock()

    def model(self, *, busy=False, lines=()):
        return model_handler(configuration=lambda: self.configuration, status=lambda: self.status,
            busy=lambda: busy, apply_configuration=self.apply, menu_scope=nullcontext,
            input_stream=io.StringIO(), output_stream=io.StringIO(), line_editor=lambda: ScriptedLines(*lines))

    def new(self, *, busy=False):
        return new_session_handler(rebuild=self.rebuild, configuration=lambda: self.configuration,
            busy=lambda: busy, status=lambda: self.status, welcome=self.welcome)

    async def test_shortcuts_reject_busy_work_and_existing_drafts_without_mutating_them(self):
        for busy, changed in ((True, False), (False, True)):
            with self.subTest(busy=busy, changed=changed):
                self.configuration.changed = changed
                before = self.configuration.snapshot()
                for name, handler in (('model', self.model(busy=busy)), ('new', self.new(busy=busy))):
                    result = await handler(InteractiveCommand(name))
                    self.assertIn('Ctrl+C' if busy else 'unsaved draft', result.text)
                self.assertEqual(before, self.configuration.snapshot())
        self.apply.assert_not_awaited()
        self.rebuild.assert_not_awaited()
        self.welcome.assert_not_called()

    async def test_model_picker_cancel_unknown_alias_and_same_model_do_not_apply(self):
        for command, lines, expected in (
            (InteractiveCommand('model'), ('back',), 'unchanged'),
            (InteractiveCommand('model', ('missing',)), (), 'Unknown model'),
            (InteractiveCommand('model', ('offline',)), (), 'Already using'),
            (InteractiveCommand('model', ('a', 'b')), (), 'usage:'),
        ):
            with self.subTest(command=command):
                result = await self.model(lines=lines)(command)
                self.assertIn(expected, result.text)
                self.assertFalse(self.configuration.changed)
        self.apply.assert_not_awaited()

    async def test_active_marker_uses_runtime_alias_and_not_saved_selection(self):
        self.status = replace(self.status, model_profile='other-active')
        result = await self.model(lines=('1',))(InteractiveCommand('model'))
        self.assertIn('saved and switched', result.text)
        self.apply.assert_awaited_once()

    async def test_failed_model_application_retains_its_draft_for_config_retry(self):
        self.status = replace(self.status, model_profile='other-active')
        self.apply.side_effect = RuntimeError('startup failed')
        reset = self.configuration.reset = Mock()
        result = await self.model()(InteractiveCommand('model', ('offline',)))
        self.assertIn('startup failed', result.text)
        self.assertIn('draft retained', result.text)
        self.assertTrue(self.configuration.changed)
        self.assertEqual(self.configuration.model, 'offline')
        reset.assert_not_called()

    async def test_credential_cancellation_keeps_active_selection_without_global_reset(self):
        self.configuration.model_setup = SimpleNamespace(credential_status=lambda alias: 'API key missing')
        self.status = replace(self.status, model_profile='other-active')
        with patch('fruitfly_agent.interactive.terminal.features.configuration.model_command.TerminalConfigurationFrontend.complete_model_credentials',
                   return_value=False) as credentials:
            result = await self.model()(InteractiveCommand('model', ('offline',)))
        credentials.assert_called_once_with('offline')
        self.assertIn('cancelled', result.text)
        self.assertFalse(self.configuration.changed)
        self.apply.assert_not_awaited()

    async def test_new_welcomes_only_after_success_and_failure_retains_old_status(self):
        self.rebuild.side_effect = OSError('cannot open replacement')
        result = await self.new()(InteractiveCommand('new'))
        self.assertIn('previous conversation retained', result.text)
        self.welcome.assert_not_called()
        self.assertEqual(self.status.session_path, 'old.jsonl')
        self.rebuild.side_effect = None
        result = await self.new()(InteractiveCommand('new'))
        self.assertIn('saved configuration', result.text)
        self.welcome.assert_called_once_with(self.status)
        self.assertIn('usage:', (await self.new()(InteractiveCommand('new', ('unexpected',)))).text)


@unittest.skipUnless(os.name == 'posix', 'requires POSIX terminal controls')
class ConfigurationMenuTerminalTests(unittest.TestCase):
    def test_real_keys_borrow_the_menu_and_restore_chat_in_color_and_plain(self):
        code = '''
import asyncio
from fruitfly_agent.interactive.terminal import TerminalFrontend
from tests.support.application import offline_session
from tests.support.configuration import MockConfiguration
asyncio.run(TerminalFrontend(offline_session(), configuration=MockConfiguration(model='offline')).run())
'''
        for no_color in (None, '1'):
            with self.subTest(no_color=no_color), TerminalProcess(code, rows=24, columns=100,
                    environment={'NO_COLOR': no_color}) as process:
                process.read_until('❯ ')
                process.send(b'/config\r')
                process.read_until('Draft model: offline')
                start = len(process.output)
                process.send(b'\x1b[B')
                process.read_until('Draft prompt: Assistant default', start=start)
                start = len(process.output)
                process.send(b'\x1b')
                process.read_until('\x1b[?1049l', start=start)
                process.send(b'/context\r')
                process.read_until('Context window', start=start)
                process.send(b'/exit\r')
                output = process.finish()
                self.assertIn('╭', output)
                self.assertIn('│', output)
                self.assertIn('\x1b[?2004l', output)
