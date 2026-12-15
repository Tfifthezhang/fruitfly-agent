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
            self.assertEqual(1, json.loads(frame.messages[-1].text)['revision'])
            self.assertIn('Trial selective-externalization', frame.messages[0].text)
            self.assertNotIn('tail', frame.messages[0].text)
            self.assertEqual(messages[1:], frame.messages[1:4])
            reference = frame.messages[0].text.split()[-1]
            source = runtime.components['readable-resources'].source(reference)
            self.assertIn('Source: ' + source, frame.messages[0].text)
            with self.assertRaises(ValueError):
                baseline.components['readable-resources'].source(reference)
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

    async def test_context_without_task_source_is_idle(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        fixture = AssemblyWorkspace(root)
        profile = HarnessProfile('test', str(fixture.model_path), 'offline',
                                 (MechanismSelection('local-env'), MechanismSelection('task-context')))
        with Session(root / 'idle.jsonl') as session:
            runtime = fixture.assemble(profile, session, catalog=builtin_catalog())
            self.assertNotIn('task-progress', runtime.components)
            pipeline = runtime.components.get('context-pipeline')
            if pipeline:
                frame = ContextFrame('', (UserMessage('Hello'),), (), 'fake', 256)
                for stage in pipeline.prepare_stages:
                    frame = stage.mechanism.transform(frame) or frame
                self.assertEqual(1, len(frame.messages))

    async def test_independent_task_components_and_scoped_evidence(self):
        from itertools import product
        from fruitfly_agent.core.data_model import AssistantMessage, ToolCallBlock
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        fixture = AssemblyWorkspace(root)
        catalog = builtin_catalog()
        for level, external in product(range(5), (False, True)):
            names = ['local-env', 'read-tool']
            names.extend(['task-management', 'task-context', 'task-verification'][:level])
            if level == 4:
                names.remove('task-context')
            if external:
                names.append('selective-externalization')
            selections = tuple(MechanismSelection(name) for name in names)
            profile = HarnessProfile('test', str(fixture.model_path), 'offline', selections)
            with self.subTest(names=names), Session(root / f'{level}-{external}.jsonl') as session:
                runtime = fixture.assemble(profile, session, catalog=catalog)
                tools = {t.name: t for t in runtime.config.tools}
                self.assertEqual('update_plan' in tools, level > 0)
                self.assertEqual('verify_progress' in tools, level >= 3)
                session.append('message', {'message': UserMessage('Inspect').to_dict()})
                messages = []
                for i in range(4):
                    request = AssistantMessage(content=[ToolCallBlock(id=str(i), name='read', input={})],
                                               stop_reason='toolUse')
                    result = ToolResultMessage(tool_call_id=str(i), content=[TextBlock('a' * 5000)])
                    for msg in (request, result):
                        session.append('message', {'message': msg.to_dict()})
                        messages.append(msg)

                async def invoke(name, **args):
                    return await tools[name].execute(ToolCallContext('call', name, args, None))

                if level:
                    await invoke('update_plan', objective='Inspect', items=[
                        dict(id='first', description='Read', requires_check=level >= 3)])
                    await invoke('record_progress', expected_revision=1, item_id='first', status='in_progress')
                frame = ContextFrame('', tuple(messages), (), 'fake', 256)
                pipeline = runtime.components.get('context-pipeline')
                for stage in pipeline.prepare_stages if pipeline else ():
                    frame = stage.mechanism.transform(frame) or frame
                self.assertEqual(external, 'resource://' in frame.messages[1].text)
                if level in (2, 3):
                    self.assertIn('available_evidence', json.loads(frame.messages[-1].text))
                if level:
                    ref = frame.messages[1].text.split()[-1] if external else '0'
                    result = await invoke('record_progress', expected_revision=2, item_id='first',
                                          status='completed', evidence_refs=[ref])
                    self.assertEqual('completed', json.loads(result.content[0].text)['status'])

    async def test_verified_review_candidate_activates_only_after_guard(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from fruitfly_agent.run.improvement.candidates import RunCandidates
        from fruitfly_agent.run.storage.artifacts import DataArtifactStore
        from fruitfly_agent.run.storage.candidates import CandidateStore
        from fruitfly_agent.core.loop import run_agent_loop
        from tests.support.faux_provider import FauxProvider

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        fixture = AssemblyWorkspace(root)
        catalog = builtin_catalog()
        provider = FauxProvider()
        fixture.registry.create.side_effect = lambda *_: provider
        selections = (MechanismSelection('local-env'), MechanismSelection('task-management'),
                      MechanismSelection('work-products'),
                      MechanismSelection('task-verification', parameters={'model_review': True}))
        profile = HarnessProfile('test', str(fixture.model_path), 'offline', selections)
        base = self.enterContext(Session(root / 'base.jsonl'))
        trial = self.enterContext(Session(root / 'trial.jsonl'))
        parent = fixture.assemble(profile, base, catalog=catalog)
        target = parent.components['text-target:task-verification']
        original = target.snapshot()
        data = json.loads(original.text)
        data['instructions']['quality_prompt'] = 'Check the cited materials independently.'
        encoded = json.dumps(data)
        target.validate_change(encoded, {'editable_fields': ['parameters.instructions.quality_prompt']})
        with self.assertRaises(ValueError):
            target.validate_options({'editable_fields': ['parameters.settings.review_image_bytes']})
        artifacts = DataArtifactStore(root / 'artifacts')
        store = CandidateStore(root / 'candidates', artifacts)
        manifest = dict(digest=parent.manifest.digest)
        from fruitfly_agent.lab.improvement.targets.bundle import ComponentTarget
        from fruitfly_agent.improvement.contracts.versions import canonical_json
        bundle = ComponentTarget('review-candidate', 'Review', [target])
        record = store.create(text=canonical_json({original.target_id: encoded}), algorithm='offline', parent_manifest=manifest,
            cases_digest='cases', direction='review', seed_score=None, validation_score=None,
            metric_calls=0, snapshot=bundle.snapshot())
        config = Mock(changed=False)
        guard = Mock(side_effect=ValueError('unverified'))

        async def prepare(candidate):
            runtime = fixture.assemble(candidate, trial, catalog=catalog)
            return SimpleNamespace(manifest=dict(digest=runtime.manifest.digest), runtime=runtime,
                                   activate_callback=None)

        service = RunCandidates(workspace=root, store=store, artifacts=artifacts,
            scope=lambda: (str(root / 'config.yaml'), 'test'), profile=lambda: profile,
            resolved_profile=lambda: profile, configuration=lambda: config,
            active_manifest=lambda: parent.manifest, active_profile=lambda: profile,
            target=lambda identity: bundle if identity == bundle.target_id else parent.components['text-target:' + identity],
            pinned_bindings={}, prepare_runtime=prepare, reload_configuration=lambda: None,
            activation_guard=guard)
        handle = await service.prepare_candidate(manifest, record.candidate_id)
        self.assertNotEqual(handle.manifest, manifest)
        with self.assertRaisesRegex(ValueError, 'unverified'):
            handle.activate_callback()
        config.save.assert_not_called()
        call = provider.respond_tool_call
        call('update_plan', dict(objective='Review', items=[dict(id='r', description='Check', requires_check=True)]))
        call('record_progress', dict(item_id='r', status='in_progress'))
        call('save_checkpoint', dict(name='draft', expected_revision=0, content='sample'))
        call('record_progress', dict(item_id='r', status='reviewing', evidence_refs=['call_3']))
        call('verify_progress', dict(item_id='r', quality=True))
        provider.respond_text('Limited evidence')
        provider.respond_text('Reported')
        await run_agent_loop(handle.runtime.config, [UserMessage('Check')])
        self.assertEqual(data['instructions']['quality_prompt'], provider.calls[-2]['system_prompt'])
        self.assertEqual(original.text, target.snapshot().text)
        def verified(candidate, proposed):
            self.assertEqual(candidate.artifact_id, record.artifact_id)
            self.assertEqual(proposed['digest'], handle.runtime.manifest.digest)
            self.assertEqual(handle.runtime.components['task-progress'].snapshot()['items'][0]['check']
                             ['quality']['status'], 'advisory')

        guard.side_effect = verified
        handle.activate_callback()
        config.save.assert_called_once()
        self.assertEqual(handle.manifest['digest'], store.read(record.candidate_id).activated_manifest_digest)
