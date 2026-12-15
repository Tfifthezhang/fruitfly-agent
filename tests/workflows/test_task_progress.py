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
        if self._testMethodName == 'test_image_review':
            from tests.support.media import write_models
            write_models(root)
        self.provider = FauxProvider()
        registry = Mock()
        registry.create.return_value = self.provider
        factory = RunApplicationFactory(cwd=root, user_root=root / '.fruitfly-user',
            environment={'TEST_API_KEY': 'offline-placeholder', 'TEST_KEY': 'offline-placeholder'}, provider_registry=registry)
        for name in ('task-management', 'task-verification', 'task-context', 'selective-externalization', 'work-products'):
            factory.configuration.set_mechanism(name, enabled=True)
        if self._testMethodName == 'test_image_review':
            factory.configuration.set_parameter('task-verification', 'model_review', 'true')
            factory.configuration.set_parameter('task-verification', 'review_image_bytes', '8192')
        if self._testMethodName == 'test_advisory_review':
            factory.configuration.set_parameter('task-verification', 'model_review', 'true')
            factory.configuration.set_parameter('task-verification', 'quality_prompt', 'Review independently')
            factory.configuration.set_parameter('task-management', 'max_completion_followups', '1')
            factory.configuration.set_parameter('task-context', 'max_context_tokens', '512')
        if self._testMethodName == 'test_standalone_interruption':
            factory.configuration.set_mechanism('task-context', enabled=False)
        if self._testMethodName == 'test_evidence_reminders':
            factory.configuration.set_parameter('task-management', 'progress_reminder_interval', '2')
            factory.configuration.set_parameter('task-context', 'max_context_tokens', '512')
        factory.configuration.save()
        factory.reload_configuration()
        self.app = AgentApplication(factory)
        self.addAsyncCleanup(self.app.close)
        self.path = root / 'tracked.jsonl'
        await self.app.start(session_path=self.path)

    async def test_standalone_interruption(self):
        import json
        call = self.provider.respond_tool_call
        call('update_plan', dict(objective='Prepare', items=[dict(id='draft', description='Write')]))
        call('record_progress', dict(item_id='draft', status='in_progress'))
        call('save_checkpoint', dict(name='one', expected_revision=0, content='draft'))
        self.provider.respond_fatal('connection reset')
        await self.app.submit('Prepare')
        self.assertEqual('interrupted', self.app.task_progress.snapshot()['items'][0]['status'])
        self.provider.respond_text('Inspecting')
        await self.app.submit('Continue')
        messages = self.provider.calls[-1]['messages']
        self.assertFalse(any(getattr(m, 'kind', '') == 'task-context' for m in messages))
        review, = [json.loads(m.text) for m in messages if getattr(m, 'kind', '') == 'task-review']
        self.assertEqual('interrupted', review['current_task']['status'])
        self.assertEqual(['save_checkpoint'], [r['tool'] for r in review['observed_evidence']])
        self.assertEqual('interrupted', self.app.task_progress.snapshot()['items'][0]['status'])

    async def test_evidence_reminders(self):
        import json

        def projection(index):
            messages = self.provider.calls[index]['messages']
            self.assertFalse(any(getattr(m, 'kind', '') == 'task-review' for m in messages))
            return json.loads(next(m.text for m in messages if getattr(m, 'kind', '') == 'task-context'))

        call = self.provider.respond_tool_call
        def save(name):
            call('save_checkpoint', dict(name=name, expected_revision=0, content='draft'))

        save('before')
        call('update_plan', dict(objective='Prepare', items=[dict(id='draft', description='Write')]))
        call('record_progress', dict(item_id='draft', status='in_progress'))
        save('one')
        save('one')
        save('two')
        call('get_plan', {})
        call('record_progress', dict(item_id='draft', status='in_progress', note='Checked'))
        save('three')
        self.provider.respond_text('Still working')
        await self.app.submit('Prepare')
        self.assertNotIn('review', projection(5))
        self.assertIn('record_progress', projection(6)['review'])
        self.assertEqual(2, len(projection(6)['observed_evidence']))
        self.assertNotIn('review', projection(7))
        self.assertNotIn('review', projection(9))
        await self.app.close()
        await self.app.start(resume=True, session_path=self.path)
        self.provider.respond_text('Inspecting')
        await self.app.submit('Continue')
        resumed = projection(-1)
        self.assertEqual('interrupted', resumed['current_task']['status'])
        self.assertIn('record_progress', resumed['review'])
        self.assertTrue(resumed['observed_evidence'])
        self.assertLessEqual(len(resumed['observed_evidence']), 3)
        self.assertEqual([], self.app.task_progress.snapshot()['items'][0]['evidence'])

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

    async def test_direct_completion_with_scoped_source(self):
        call = self.provider.respond_tool_call
        spec = dict(objective='Write', items=[dict(id='a', description='Save', required_tools=['save_checkpoint'],
                                                              expected_json='{"name":"report","revision":1}')])
        call('update_plan', spec)
        call('update_plan', dict(spec, expected_revision=1))
        call('record_progress', dict(expected_revision=1, item_id='a', status='in_progress'))
        call('save_checkpoint', dict(name='report', expected_revision=0, content='Text'))
        for ref in ['resource://foreign/selective/messages/session:1', 'call_4']:
            call('record_progress', dict(expected_revision=2, item_id='a', status='completed', evidence_refs=[ref]))
        self.provider.respond_text('Saved')
        await self.app.submit('Write')
        results = [m for m in self.provider.calls[-1]['messages'] if m.role == 'toolResult']
        self.assertTrue(results[-2].is_error)
        self.assertIn('available_evidence', results[-2].text)
        state = self.app.task_progress.snapshot()
        self.assertEqual('completed', state['status'])
        self.assertEqual('passed', state['items'][0]['check']['status'])
        self.assertEqual(state['items'][0]['evidence'][0]['source'], state['items'][0]['check']['matched_source'])

    async def test_advisory_review(self):
        call = self.provider.respond_tool_call
        import json
        call('update_plan', dict(objective='Review ' * 160, items=[dict(id='r', description='Read', requires_check=True)]))
        call('record_progress', dict(expected_revision=1, item_id='r', status='in_progress'))
        call('save_checkpoint', dict(name='report', expected_revision=0, content='Text'))
        self.provider.respond_text('Premature finish')
        call('record_progress', dict(expected_revision=2, item_id='r', status='reviewing', evidence_refs=['call_3']))
        call('verify_progress', dict(expected_revision=3, item_id='r', quality=True))
        self.provider.respond_text('Limited evidence')
        self.provider.respond_text('Done')
        await self.app.submit('Review')
        view = self.app.task_progress.snapshot()
        self.assertEqual('reviewing', view['items'][0]['status'])
        self.assertEqual('Limited evidence', view['items'][0]['check']['quality']['findings'])
        self.assertFalse(self.provider.calls[-2]['tools'])
        self.assertEqual('Review independently', self.provider.calls[-2]['system_prompt'])
        projections = [m for request in self.provider.calls for m in request['messages']
                       if getattr(m, 'kind', '') == 'task-context']
        self.assertTrue(projections)
        for message in projections:
            self.assertLessEqual(len(message.text.encode()), 512)
            self.assertIn('omitted', json.loads(message.text))
        self.assertFalse(any(getattr(m, 'kind', '') == 'task-review'
                             for request in self.provider.calls for m in request['messages']))
        self.assertEqual(8, len(self.provider.calls))
        await self.app.close()
        await self.app.start(resume=True, session_path=self.path)
        self.assertEqual(view, self.app.task_progress.snapshot())

    async def test_response_only_and_explicit_acceptance(self):
        call = self.provider.respond_tool_call
        call('update_plan', dict(objective='Explain', items=[
            dict(id='answer', description='Reply', response_only=True)]))
        call('record_progress', dict(expected_revision=1, item_id='answer', status='in_progress'))
        self.provider.respond_text('Explanation')
        await self.app.submit('Explain')
        progress = self.app.task_progress
        view = progress.snapshot()
        self.assertEqual('completed', view['status'])
        self.assertIn('response', view['items'][0])
        accepted = progress.control('accept', 'answer', view['revision'])
        self.assertEqual('accepted', accepted['items'][0]['acceptance'])
        revised = progress.control('reopen', 'answer', accepted['revision'])
        self.assertNotIn('response', revised['items'][0])

    async def test_unmatched_text_cannot_pass_and_question_keeps_evidence(self):
        call = self.provider.respond_tool_call
        call('update_plan', dict(objective='Inspect', items=[
            dict(id='a', description='Compare', expected_text_sha256='0' * 64)]))
        call('record_progress', dict(expected_revision=1, item_id='a', status='in_progress'))
        call('save_checkpoint', dict(name='draft', expected_revision=0, content='Text'))
        call('record_progress', dict(expected_revision=2, item_id='a', status='completed', evidence_refs=['call_3']))
        self.provider.respond_text('Mismatch')
        await self.app.submit('Compare')
        item = self.app.task_progress.snapshot()['items'][0]
        self.assertEqual('failed', item['check']['status'])
        self.assertEqual('reviewing', item['status'])
        self.provider.respond_text('Still reviewing')
        await self.app.submit('Status?')
        state = self.app.task_progress.snapshot()
        call('update_plan', dict(expected_revision=state['revision'] + 1, questions=state['pending_sources'],
                                 constraints=['Keep references'], affected_items=['a']))
        self.provider.respond_text('Noted')
        await self.app.submit('Keep references')
        after = self.app.task_progress.snapshot()
        self.assertEqual(state['pending_sources'], after['questions'])
        self.assertEqual('stale', after['items'][0]['check']['status'])
        self.assertEqual(1, len(after['pending_sources']))

    async def test_bound_revision_and_replaced_artifact_invalidate_dependents(self):
        call = self.provider.respond_tool_call
        call('update_plan', dict(objective='Save', items=[
            dict(id='a', description='Write', artifact_name='draft'),
            dict(id='b', description='Inspect', dependencies=['a'])]))
        call('record_progress', dict(item_id='a', status='in_progress'))
        call('save_checkpoint', dict(name='draft', expected_revision=0, content='First'))
        call('record_progress', dict(item_id='a', status='completed', evidence_refs=['call_3']))
        call('record_progress', dict(item_id='b', status='in_progress'))
        call('save_checkpoint', dict(name='draft', expected_revision=1, content='Second'))
        self.provider.respond_text('Recheck')
        await self.app.submit('Write')
        view = self.app.task_progress.snapshot()
        self.assertEqual(['needs_revision', 'needs_revision'], [i['status'] for i in view['items']])
        self.assertEqual('stale', view['items'][0]['check']['status'])

    async def test_report_claims_and_mixed_input(self):
        call = self.provider.respond_tool_call
        call('update_plan', dict(objective='Prepare', items=[dict(id='one', description='First')]))
        self.provider.respond_text('[[verified:one]] session:99999')
        await self.app.submit('Prepare')
        view = self.app.task_progress.snapshot()
        self.assertEqual(['verified:one'], view['last_report']['unsupported_claims'])
        self.assertEqual(['session:99999'], view['last_report']['unbound_sources'])
        self.provider.respond_text('Reviewing')
        await self.app.submit('How far? Also shorten it.')
        source = self.app.task_progress.snapshot()['pending_sources'][0]
        call('update_plan', dict(message_actions=[dict(source=source, kind='constraint', text='Shorten')]))
        self.provider.respond_text('Noted')
        await self.app.submit('Continue')
        view = self.app.task_progress.snapshot()
        self.assertEqual(['Shorten'], view['constraints'])
        self.assertNotIn(source, view['pending_sources'])
        self.assertEqual(1, len(view['pending_sources']))

    async def test_image_review(self):
        from tests.support.media import png_bytes, image
        (self.path.parent / 'input.png').write_bytes(png_bytes())
        call = self.provider.respond_tool_call
        call('update_plan', dict(objective='Review', items=[dict(id='r', description='Check', requires_check=True)]))
        call('record_progress', dict(item_id='r', status='in_progress'))
        call('read', dict(path='input.png'))
        call('record_progress', dict(item_id='r', status='reviewing', evidence_refs=['call_3']))
        call('verify_progress', dict(item_id='r', quality=True))
        self.provider.respond_text('Reviewed fixture')
        self.provider.respond_text('Reported')
        await self.app.submit('Review')
        self.assertIn(image(), self.provider.calls[-2]['messages'][0].content)
        view = self.app.task_progress.snapshot()
        self.assertEqual(1, view['items'][0]['check']['quality']['image_count'])

    async def test_stale_implicit_write_does_not_override_control(self):
        from fruitfly_agent.core.data_model import AssistantMessage, ToolCallBlock
        from fruitfly_agent.core.model_stream import AssistantMessageEventStream, StreamDone
        call = self.provider.respond_tool_call
        call('update_plan', dict(objective='Inspect', items=[dict(id='r', description='Inspect')]))

        def concurrent_control(ctx, *, signal):
            async def stream():
                progress = self.app.task_progress
                progress.control('pause', '', 1)
                progress.control('continue', '', 2)
                yield StreamDone(result=AssistantMessage(stop_reason='toolUse', content=[
                    ToolCallBlock(id='stale', name='record_progress', input=dict(item_id='r', status='in_progress'))]))
            return AssistantMessageEventStream(stream())

        self.provider.script.append(concurrent_control)
        self.provider.respond_text('Recheck')
        await self.app.submit('Inspect')
        view = self.app.task_progress.snapshot()
        self.assertEqual(3, view['revision'])
        result = next(m for m in reversed(self.provider.calls[-1]['messages']) if m.role == 'toolResult')
        self.assertIn('revision_conflict', result.text)
