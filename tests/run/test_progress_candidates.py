"""Exercise owner grants, mounted resources and Session isolation through Run."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from fruitfly_agent.core.context import ContextFrame
from fruitfly_agent.core.data_model import TextBlock, ToolResultMessage, UserMessage
from fruitfly_agent.core.session import Session
from fruitfly_agent.core.tool_runtime import ToolCallContext
from fruitfly_agent.lab.catalog import builtin_catalog, MechanismSelection
from fruitfly_agent.run.configuration import HarnessProfile
from tests.support.assembly import AssemblyWorkspace


class ProgressCandidateTests(unittest.IsolatedAsyncioTestCase):
    async def test_isolated_candidates_change_tools_and_projections(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        fixture = AssemblyWorkspace(root)
        catalog = builtin_catalog()
        fields = {'task-management': 'planning', 'task-verification': 'review',
                  'task-context': 'usage', 'selective-externalization': 'usage'}
        selections = tuple(MechanismSelection(name) for name in ('local-env', 'read-tool', *fields))
        profile = HarnessProfile('test', str(fixture.model_path), 'offline', selections)
        with Session(root / 'base.jsonl') as base, Session(root / 'candidate.jsonl') as trial:
            baseline = fixture.assemble(profile, base, catalog=catalog)
            candidates = list(selections[:2])
            for selection in selections[2:]:
                owner = selection.mechanism_id
                target = baseline.components['text-target:' + owner]
                data = json.loads(target.snapshot().text)
                key = fields[owner]
                data['instructions'][key] = 'Trial ' + owner
                encoded = json.dumps(data)
                target.validate_change(encoded, {'editable_fields': ['parameters.instructions.' + key]})
                with self.assertRaises(ValueError):
                    target.validate_options({'editable_fields': ['parameters.settings.store']})
                candidates.append(replace(selection, parameters=target.parse(encoded)))
                self.assertNotEqual(target.values[key], data['instructions'][key])
            runtime = fixture.assemble(replace(profile, mechanisms=tuple(candidates)), trial, catalog=catalog)
            self.assertNotEqual(runtime.manifest.digest, baseline.manifest.digest)
            tools = {t.name: t for t in runtime.config.tools}
            self.assertEqual('Trial task-management', tools['update_plan'].description)
            self.assertEqual('Trial task-verification', tools['verify_progress'].description)
            trial.append('message', {'message': UserMessage('Prepare').to_dict()})
            await tools['update_plan'].execute(ToolCallContext('one', 'update_plan',
                dict(expected_revision=0, objective='Prepare', items=[dict(id='first', description='Test')]), None))
            self.assertEqual(0, baseline.components['task-progress'].snapshot()['revision'])
            messages = tuple(ToolResultMessage(tool_call_id=str(i), content=[TextBlock('A' * 5000 + 'tail')])
                             for i in range(4))
            for message in messages:
                trial.append('message', {'message': message.to_dict()})
            frame = ContextFrame('', messages, (), 'fake', 256)
            for stage in runtime.components['context-pipeline'].prepare_stages:
                frame = stage.mechanism.transform(frame) or frame
            self.assertIn('Trial task-context', frame.messages[-1].text)
            self.assertIn('Trial selective-externalization', frame.messages[0].text)
            self.assertNotIn('tail', frame.messages[0].text)
            self.assertEqual(messages[1:], frame.messages[1:4])
            reference = frame.messages[0].text.split()[-1]
            self.assertTrue(runtime.components['readable-resources'].read(reference).endswith(b'tail'))
            with self.assertRaises(ValueError):
                baseline.components['readable-resources'].read(reference)

    async def test_child_handoff_scopes_checkpoint_to_execution(self):
        from tests.support.subagents import ChildFixture
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        fixture = ChildFixture(root)
        service = fixture.service()
        self.addAsyncCleanup(service.close)
        service.begin()
        child = service.spawn('Inspect')
        producer = child['agent_id']
        receipt = dict(producer=producer, name='draft', revision=2, artifact_id='sha256:' + 'a'*64)
        service.observe_product(receipt)
        await service.wait([(producer, child['run_id'])], timeout_seconds=2)
        result = fixture.store.read_result(service.detail(producer, child['run_id']))
        self.assertEqual(receipt, result['handoff']['latest_checkpoint'])
        follow = service.send(producer, child['run_id'], 'followup', 'Review')
        await service.wait([(producer, follow['run_id'])], timeout_seconds=2)
        result = fixture.store.read_result(service.detail(producer, follow['run_id']))
        self.assertIsNone(result['handoff']['latest_checkpoint'])

    def test_passive_host_lookup_never_executes_a_command(self):
        from unittest.mock import patch
        from fruitfly_agent.run.configuration.inspection import host_commands
        with patch('shutil.which', side_effect=['/bin/example', None]), patch('subprocess.Popen') as start:
            self.assertEqual({'example': True, 'absent': False}, host_commands(['example', 'absent']))
            with self.assertRaises(ValueError):
                host_commands(['../bin/example'])
            start.assert_not_called()
