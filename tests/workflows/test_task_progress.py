"""User controls, checks, suspension and task state recovery."""
from __future__ import annotations
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from fruitfly_agent.core.session import Session
from tests.support.faux_provider import FauxProvider
from tests.support.run import _write_catalog


class TaskProgressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from fruitfly_agent.interactive import AgentApplication
        from fruitfly_agent.run import RunApplicationFactory
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        _write_catalog(root / '.fruitfly/models.yaml', {'offline': 'offline-model'})
        self.provider = FauxProvider()
        registry = Mock()
        registry.create.return_value = self.provider
        factory = RunApplicationFactory(cwd=root, user_root=root / '.fruitfly-user',
            environment={'TEST_API_KEY': 'offline-placeholder'}, provider_registry=registry)
        for name in ('task-management', 'task-verification', 'task-context', 'selective-externalization', 'work-products'):
            factory.configuration.set_mechanism(name, enabled=True)
        factory.configuration.save()
        factory.reload_configuration()
        self.app = AgentApplication(factory)
        self.addAsyncCleanup(self.app.close)
        self.path = root / 'tracked.jsonl'
        await self.app.start(session_path=self.path)

    async def test_review_and_resume(self):
        call = self.provider.respond_tool_call
        call('update_plan', dict(expected_revision=0, objective='Prepare report',
            items=[dict(id='draft', description='Write report', requires_check=True),
                   dict(id='publish', description='Present report', dependencies=['draft'])]))
        call('record_progress', dict(expected_revision=1, item_id='draft', status='in_progress'))
        call('save_checkpoint', dict(name='report', expected_revision=0, content='First draft'))
        call('record_progress', dict(expected_revision=2, item_id='draft', status='reviewing', evidence_refs=['call_3']))
        call('verify_progress', dict(expected_revision=3, item_id='draft'))
        call('record_progress', dict(expected_revision=4, item_id='draft', status='completed'))
        call('record_progress', dict(expected_revision=5, item_id='publish', status='in_progress'))
        self.provider.respond_text('Draft saved')
        await self.app.submit('Prepare report')
        for m in self.provider.calls[-1]['messages']:
            if m.role == 'toolResult':
                self.assertFalse(m.is_error, m.text)
        self.assertEqual(6, self.app.task_progress.snapshot()['revision'])
        await self.app.close()
        await self.app.start(resume=True, session_path=self.path)
        view = self.app.task_progress.snapshot()
        self.assertEqual('passed', view['items'][0]['check']['status'])
        self.assertEqual('interrupted', view['items'][1]['status'])
        self.provider.respond_text('Reviewing changes')
        await self.app.submit('Change the audience')
        source = self.app.task_progress.snapshot()['pending_sources'][0]
        call('get_plan', dict(source=source))
        self.provider.respond_text('Read the correction')
        await self.app.submit('Review')
        result = next(m for m in reversed(self.provider.calls[-1]['messages']) if m.role == 'toolResult')
        self.assertIn('Change the audience', result.text)

    async def test_controls_and_user_resource(self):
        from fruitfly_agent.interactive.contracts.commands import InteractiveCommand
        from fruitfly_agent.interactive.terminal.features.plan import plan_handler
        path = self.path.parent / 'input file.txt'
        path.write_text('User selected text')
        from fruitfly_agent.interactive import TerminalFrontend
        from fruitfly_agent.interactive.interaction.commands import parse_command
        import io
        terminal = TerminalFrontend(self.app, input_stream=io.StringIO(), output_stream=io.StringIO())
        selected = await terminal.commands.execute(parse_command(f'/resource "{path}"'))
        ref = selected.submit_prompt.split()[-1]
        self.assertTrue(ref.startswith('resource://'))
        call = self.provider.respond_tool_call
        call('update_plan', dict(expected_revision=0, objective='Check input',
                                 items=[dict(id='review', description='Review input')]))
        call('request_user_input', dict(expected_revision=1, item_id='review',
                                       note='Which section?', request_kind='clarification'))
        self.provider.respond_text('Waiting')
        await self.app.submit('Inspect ' + ref)
        progress = self.app.task_progress
        handler = plan_handler(lambda: progress, lambda: False, Mock())
        def command(*args):
            return handler(InteractiveCommand('plan', args))
        self.assertIn('Which section?', command('blockers').text)
        self.assertIn('Which section?', command('1').text)
        self.assertIn('paused', command('pause').text)
        self.assertIsNotNone(command('continue').submit_prompt)
        self.assertIn('item_waiting_for_user', command('history').text)
        self.assertIn('cancelled', command('cancel', 'review').text)
        self.assertIn('needs_revision', command('reopen', 'review').text)
        with self.assertRaisesRegex(ValueError, 'revision conflict'):
            progress.control('pause', '', 1)
        await self.app.close()
        await self.app.start(resume=True, session_path=self.path)
        self.assertEqual(ref, self.app.attach_resource(str(path)))
        self.assertEqual('needs_revision', self.app.task_progress.snapshot()['items'][0]['status'])

    async def test_invalid_dependency_and_self_evidence_do_not_advance(self):
        call = self.provider.respond_tool_call
        call('update_plan', dict(expected_revision=0, objective='Test',
            items=[dict(id='a', description='First', dependencies=['a'])]))
        call('update_plan', dict(expected_revision=0, objective='Test',
            items=[dict(id='a', description='First'), dict(id='b', description='Next', dependencies=['a'])]))
        call('record_progress', dict(expected_revision=1, item_id='b', status='in_progress'))
        call('record_progress', dict(expected_revision=1, item_id='a', status='in_progress'))
        call('record_progress', dict(expected_revision=2, item_id='a', status='completed', evidence_refs=['call_4']))
        self.provider.respond_text('Cannot establish completion')
        await self.app.submit('Check dependencies')
        messages = self.provider.calls[-1]['messages']
        self.assertEqual([True, False, True, False, True], [m.is_error for m in messages if m.role == 'toolResult'])
        self.assertEqual(2, self.app.task_progress.snapshot()['revision'])
        self.assertEqual(1, sum(getattr(m, 'kind', '') == 'task-context' for m in messages))

    async def test_failed_verification_blocks_completion_and_rollback_is_detected(self):
        from fruitfly_agent.run.storage.locations import SessionLocations
        call = self.provider.respond_tool_call
        call('update_plan', dict(expected_revision=0, objective='Verify report',
            items=[dict(id='draft', description='Inspect draft', required_tools=['read'])]))
        call('record_progress', dict(expected_revision=1, item_id='draft', status='in_progress'))
        call('save_checkpoint', dict(name='draft', expected_revision=0, content='Report'))
        call('record_progress', dict(expected_revision=2, item_id='draft', status='reviewing', evidence_refs=['call_3']))
        call('verify_progress', dict(expected_revision=3, item_id='draft'))
        call('record_progress', dict(expected_revision=4, item_id='draft', status='completed'))
        self.provider.respond_text('Review still needed')
        await self.app.submit('Check the saved report')
        view = self.app.task_progress.snapshot()
        self.assertEqual('failed', view['items'][0]['check']['status'])
        self.assertEqual('reviewing', view['items'][0]['status'])
        locator = SessionLocations(self.path).task / 'state/current.json'
        earlier = locator.read_bytes()
        self.app.task_progress.control('pause', '', view['revision'])
        await self.app.close()
        locator.write_bytes(earlier)
        with self.assertRaisesRegex(ValueError, 'rolled back'):
            await self.app.start(resume=True, session_path=self.path)

    async def test_cancellation_preserves_interrupted_state_without_replaying(self):
        import asyncio
        from fruitfly_agent.core.model_stream import AssistantMessageEventStream, StreamDone
        from fruitfly_agent.core.data_model import AssistantMessage
        waiting = asyncio.Event()
        def stalled(ctx, *, signal):
            async def stream():
                waiting.set()
                await signal.wait()
                yield StreamDone(result=AssistantMessage(stop_reason='aborted'))
            return AssistantMessageEventStream(stream())
        call = self.provider.respond_tool_call
        call('update_plan', dict(expected_revision=0, objective='Prepare',
            items=[dict(id='draft', description='Draft')]))
        call('record_progress', dict(expected_revision=1, item_id='draft', status='in_progress'))
        self.provider.script.append(stalled)
        task = asyncio.create_task(self.app.submit('Prepare'))
        await asyncio.wait_for(waiting.wait(), 5)
        self.assertTrue(self.app.cancel())
        result = await asyncio.wait_for(task, 5)
        self.assertEqual('aborted', result.stop_reason)
        self.assertEqual('interrupted', self.app.task_progress.snapshot()['items'][0]['status'])
        await self.app.close()
        await self.app.start(resume=True, session_path=self.path)
        self.assertEqual('interrupted', self.app.task_progress.snapshot()['items'][0]['status'])
        self.assertEqual(3, len(self.provider.calls))
