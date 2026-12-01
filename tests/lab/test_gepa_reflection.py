import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.improvement.components.registry import ComponentRegistry
from fruitfly_agent.improvement.contracts.editing import ResearchProposalRequest
from fruitfly_agent.improvement.contracts.plans import RunPlan
from fruitfly_agent.improvement.contracts.tasks import Resource, TaskMaterial
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from fruitfly_agent.improvement.stages.services import StageServices
from fruitfly_agent.lab.base_prompt.target import BasePromptTarget
from fruitfly_agent.lab.improvement.components.text import TextComponentAdapter
from fruitfly_agent.lab.improvement.editor.factory import create_editor
from fruitfly_agent.lab.improvement.editor.methods.gepa_reflection import compat
from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts
from tests.support.faux_provider import FauxProvider
from tests.support.stages import Runner, version
from tests.support.reflection import FixtureSignature


class GEPAReflectionTests(IsolatedAsyncioTestCase):
    async def test_one_draft_and_one_attribution_call_make_a_shared_candidate(self):
        artifacts = MemoryArtifacts()
        components = ComponentRegistry((TextComponentAdapter(BasePromptTarget('Verify output.'), 'system-prompt'),))
        plan = RunPlan('gepa', version(), ('base_prompt',),
                       component_options={'base_prompt': {'editable_fields': ['parameters.instructions.system']}})
        components.configure(plan.component_options)
        baseline = components.snapshot()
        task = TaskMaterial('task', 'Produce a usable output.')
        record = await Runner().execute(plan, task, baseline)
        scope = [{'task_id': task.task_id, 'material_id': task.material_id, 'run_ids': [record.run_id]}]
        packet = {'membership': scope, 'scope_id': content_hash(canonical_json(scope)), 'group_findings': [],
                  'cards': [{'task_id': task.task_id, 'input': {'artifact_id': content_hash(task.instruction)},
                             'executions': [{'run_id': record.run_id, 'events': None,
                                 'output': {'artifact_id': content_hash(record.output)}, 'observations': [],
                                 'observation_supply': 'not_supplied'}]}]}
        resource = Resource('organization/reflection-packet.json', artifacts.put(canonical_json(packet).encode()))
        request = ResearchProposalRequest(plan, (task,), baseline, (record,), (resource,))
        provider = FauxProvider()
        provider.respond_text('Verify the existence and usability of the required output.')
        provider.respond_text(json.dumps({'reasons': [{'component_id': 'base_prompt',
            'explanation': 'The retained output lacks a demonstrated check.',
            'expected_effect': 'Make verification observable.', 'evidence_ids': [record.run_id]}],
            'decision': {'kind': 'candidate', 'explanation': 'One shared verification change',
                         'baseline_applicability': 'Compared against the supplied parent.'}}))
        with patch.object(compat, 'signature', return_value=FixtureSignature):
            editor = create_editor(AgentLoopConfig(provider=provider), artifacts, components,
                                   options={'method': 'gepa-reflection'})
        async with StageServices(plan) as services:
            candidate = await editor.edit('propose', request, services)
            self.assertEqual(candidate.changed_ids, ('base_prompt',))
            self.assertEqual(services.proposal_decision.kind, 'candidate')
            self.assertEqual(services.used['model'], 2)
        self.assertEqual(len(provider.calls), 2)
        self.assertTrue(all(not call['tools'] for call in provider.calls))
        self.assertIn('Verify output.', baseline.component('base_prompt').files[0].text)

    def test_workspace_editor_does_not_load_gepa(self):
        with patch.object(compat, 'signature', side_effect=AssertionError('GEPA dependency loaded')):
            editor = create_editor(AgentLoopConfig(provider=FauxProvider()), MemoryArtifacts(), None)
        self.assertEqual(editor.implementation_id, 'workspace-editor-v1')

    def test_multicomponent_scope_admits_text_and_rejects_numeric_only_before_model(self):
        from fruitfly_agent.lab.improvement.editor.factory import validate_proposal_scope
        with patch.object(compat, 'signature', side_effect=AssertionError('Dependency loaded')):
            with self.assertRaisesRegex(ValueError, 'authorized text instruction field'):
                validate_proposal_scope(
                    {'method': 'gepa-reflection'}, ('bash-tool',),
                    {'bash-tool': {'editable_fields': ['parameters.settings.default_timeout_seconds']}},
                )
            validate_proposal_scope(
                {'method': 'gepa-reflection'}, ('base_prompt', 'bash-tool'),
                {'base_prompt': {'editable_fields': ['parameters.instructions.system']},
                 'bash-tool': {'editable_fields': ['parameters.instructions.description']}},
            )

    async def test_gepa_can_select_and_edit_non_base_prompt_text_surface(self):
        from fruitfly_agent.lab.tools.registration import definitions as tool_definitions
        from fruitfly_agent.lab.catalog.adapters.parameters import ParameterTarget

        artifacts = MemoryArtifacts()
        read_def = next(d for d in tool_definitions() if d.descriptor.mechanism_id == 'read-tool')
        read_target = ParameterTarget(read_def, {'description': 'Read a file.'}, ('description',))
        components = ComponentRegistry((
            TextComponentAdapter(BasePromptTarget('Verify output.'), 'system-prompt'),
            TextComponentAdapter(read_target, 'mechanism-parameters'),
        ))
        plan = RunPlan(
            'gepa-multi', version(), ('base_prompt', 'read-tool'),
            component_options={
                'base_prompt': {'editable_fields': ['parameters.instructions.system']},
                'read-tool': {'editable_fields': ['parameters.instructions.description']},
            },
        )
        components.configure(plan.component_options)
        baseline = components.snapshot()
        task = TaskMaterial('task', 'Read output before finishing.')
        record = await Runner().execute(plan, task, baseline)
        scope = [{'task_id': task.task_id, 'material_id': task.material_id, 'run_ids': [record.run_id]}]
        packet = {'membership': scope, 'scope_id': content_hash(canonical_json(scope)), 'group_findings': [],
                  'cards': [{'task_id': task.task_id, 'input': {'artifact_id': content_hash(task.instruction)},
                             'executions': [{'run_id': record.run_id, 'events': None,
                                 'output': {'artifact_id': content_hash(record.output)}, 'observations': [],
                                 'observation_supply': 'not_supplied'}]}]}
        resource = Resource('organization/reflection-packet.json', artifacts.put(canonical_json(packet).encode()))
        request = ResearchProposalRequest(plan, (task,), baseline, (record,), (resource,))
        provider = FauxProvider()
        provider.respond_text(json.dumps({'selected': [{
            'component_id': 'read-tool', 'field': 'parameters.instructions.description',
            'entry_id': None, 'sub_field': None,
        }]}))
        provider.respond_text('Read a file and verify its contents against source requirements.')
        provider.respond_text(json.dumps({'reasons': [{'component_id': 'read-tool',
            'explanation': 'Clarify read-tool verification guidance.',
            'expected_effect': 'Agents use read-tool to verify outputs.', 'evidence_ids': [record.run_id]}],
            'decision': {'kind': 'candidate', 'explanation': 'Updated read-tool description',
                         'baseline_applicability': 'Applies to file verification.'}}))
        with patch.object(compat, 'signature', return_value=FixtureSignature):
            editor = create_editor(AgentLoopConfig(provider=provider), artifacts, components,
                                   options={'method': 'gepa-reflection'})
        async with StageServices(plan) as services:
            candidate = await editor.edit('propose', request, services)
            self.assertEqual(candidate.changed_ids, ('read-tool',))
            self.assertEqual(services.used['model'], 3)

    async def test_funnel_from_digest_and_contrastive_organizer_to_gepa_reflection(self):
        from fruitfly_agent.core.data_model import AssistantMessage, TextBlock
        from fruitfly_agent.core.model_stream import AssistantMessageEventStream, StreamDone
        from fruitfly_agent.improvement.contracts.organization import OrganizationRequest
        from fruitfly_agent.improvement.execution.facts import ensure_facts
        from fruitfly_agent.lab.improvement.evidence.digest import DIGEST_PATH
        from fruitfly_agent.lab.improvement.evidence.indexing import organize_evidence
        from fruitfly_agent.lab.improvement.grouping.eligibility import attach_group_context
        from fruitfly_agent.lab.improvement.organizer import ContrastiveOrganizer, OrganizerInstructions
        from fruitfly_agent.lab.improvement.organizer.registration import normalize as normalize_org
        from fruitfly_agent.improvement.contracts.research import ResearchBatch

        artifacts = MemoryArtifacts()
        components = ComponentRegistry((TextComponentAdapter(BasePromptTarget('Verify output.'), 'system-prompt'),))
        plan = RunPlan('gepa-funnel', version(), ('base_prompt',),
                       component_options={'base_prompt': {'editable_fields': ['parameters.instructions.system']}})
        components.configure(plan.component_options)
        baseline = components.snapshot()

        t_fail = TaskMaterial('t-fail', 'Build extension and run verification')
        t_pass = TaskMaterial('t-pass', 'Convert CSV to JSON and verify')
        r_fail = await Runner().execute(plan, t_fail, baseline)
        r_pass = await Runner().execute(plan, t_pass, baseline)
        f_trace = '\n'.join([
            json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'id': 'c1', 'name': 'write', 'input': json.dumps({'path': '/app/ext.c', 'content': 'int x;'})},
            ]}}),
            json.dumps({'message': {'role': 'toolResult', 'toolCallId': 'c1', 'content': [{'type': 'text', 'text': 'wrote'}]}}),
        ]).encode('utf-8')
        p_trace = '\n'.join([
            json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'id': 'c2', 'name': 'write', 'input': json.dumps({'path': '/app/out.json', 'content': '{}'})},
            ]}}),
            json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'id': 'c3', 'name': 'bash', 'input': json.dumps({'command': 'python3 -c "import json; json.load(open(\'/app/out.json\'))"'})},
            ]}}),
        ]).encode('utf-8')
        from dataclasses import replace as dc_replace
        r_fail = organize_evidence(t_fail, ensure_facts(dc_replace(r_fail, run_id='run-fail', artifacts=(
            Resource('agent/0/reading-trajectory.jsonl', artifacts.put(f_trace), 'application/x-ndjson', 'trajectory'),
        )), artifacts), artifacts)
        r_pass = organize_evidence(t_pass, ensure_facts(dc_replace(r_pass, run_id='run-pass', artifacts=(
            Resource('agent/0/reading-trajectory.jsonl', artifacts.put(p_trace), 'application/x-ndjson', 'trajectory'),
        )), artifacts), artifacts)
        # Attach grouping/context.json just as stage_contrastive compose() does.
        batch = ResearchBatch((t_fail, t_pass), (r_fail, r_pass), ())
        batch = attach_group_context(batch, {
            'quality': {'members': 2, 'failure_evidence': 1, 'normal_anchors': 1},
            'members': [{'task_id': t_fail.task_id, 'run_ids': [r_fail.run_id]},
                        {'task_id': t_pass.task_id, 'run_ids': [r_pass.run_id]}],
            'parent': {'assurance': 'unknown'},
            'stage': 'mod_verification',
            'evidence_purpose': 'complete_contrast',
            'anchor_missing': False,
            'anchor_reused': False,
            'members_detail': [
                {'run_id': r_fail.run_id, 'role': 'failure', 'primary_stage': 'mod_verification'},
                {'run_id': r_pass.run_id, 'role': 'success_anchor', 'primary_stage': 'mod_verification'},
            ],
        }, artifacts.put)

        # Verify persisted evidence/digest.json exists on both records.
        self.assertTrue(all(any(a.path == DIGEST_PATH for a in r.artifacts) for r in batch.records))

        # Step 1: ContrastiveOrganizer produces unified reflection-packet.json (v2).
        org_provider = FauxProvider()
        def org_reply(view, signal=None):
            dossier = json.loads(view.messages[-1].content.split('Contrastive batch dossier JSON:\n', 1)[1])
            cmap = {row['role']: {'path': row['path'], 'citation_id': row['citation_id']} for row in dossier['citation_map']}
            guide = {
                'schema_version': 2,
                'sections': [{'title': 'mod_verification fork', 'summary': 'Anchor verified after write.', 'sources': [cmap['dossier']]}],
                'findings': [{
                    'issue_id': 'F1-verify-after-write',
                    'signal': 'Failure stopped after write while anchor verified output.',
                    'facts': [{'text': 'Failure wrote ext.c without verify.', 'sources': [cmap['failure']]}],
                    'hypotheses': ['Require post-edit verification.'],
                    'counterevidence': ['Anchor ran verification script after write.'],
                    'unknowns': [],
                    'run_ids': [r_fail.run_id],
                    'control_ids': [r_pass.run_id],
                    'status': 'ready_for_proposal',
                }],
            }
            async def evs():
                yield StreamDone(AssistantMessage([TextBlock(json.dumps(guide))], stop_reason='stop'))
            return AssistantMessageEventStream(evs())

        org_provider.script.append(org_reply)
        org_cfg = normalize_org({'settings': {'method': 'contrastive'}})
        org = ContrastiveOrganizer(AgentLoopConfig(org_provider), artifacts,
                                   instructions=OrganizerInstructions(**org_cfg['instructions']),
                                   options=org_cfg['settings'])
        async with StageServices(plan) as services:
            view = await org.organize(OrganizationRequest(batch.tasks, batch.records), services)

        packet_res = next(r for r in view.resources if r.path == 'organization/reflection-packet.json')
        packet_data = json.loads(artifacts.read(packet_res.artifact_id))
        self.assertEqual(packet_data['packet_version'], 2)
        self.assertEqual(packet_data['group_context']['stage'], 'mod_verification')

        # Step 2: GEPAReflectionEditor seamlessly consumes the ContrastiveOrganizer packet.
        captured_examples = []
        gepa_provider = FauxProvider()
        gepa_provider.respond_text('Always verify edited files before finishing.')
        gepa_provider.respond_text(json.dumps({
            'reasons': [{'component_id': 'base_prompt', 'explanation': 'Add post-write verification.',
                         'expected_effect': 'Prevent unverified edits.', 'evidence_ids': [r_fail.run_id]}],
            'decision': {'kind': 'candidate', 'explanation': 'Post-write verification rule.',
                         'baseline_applicability': 'Compared against anchor.'},
        }))

        def fake_render(adapter, instruction, examples, template):
            captured_examples.extend(examples)
            return canonical_json({'instruction': instruction, 'examples': examples})

        with patch.object(compat, 'signature', return_value=FixtureSignature), \
             patch.object(compat, 'render', side_effect=fake_render), \
             patch.object(compat, 'parse', side_effect=lambda _a, raw: raw):
            editor = create_editor(AgentLoopConfig(provider=gepa_provider), artifacts, components,
                                   options={'method': 'gepa-reflection'})
            async with StageServices(plan) as services:
                candidate = await editor.edit(
                    'propose',
                    ResearchProposalRequest(plan, batch.tasks, baseline, batch.records, (packet_res,)),
                    services,
                )
        self.assertEqual(candidate.changed_ids, ('base_prompt',))
        self.assertEqual(len(captured_examples), 2)
        for ex in captured_examples:
            self.assertIn('contrastive_slice', ex['Generated Outputs'])
            self.assertEqual(ex['Feedback']['group_stage'], 'mod_verification')
            self.assertIn('group_role', ex['Feedback'])
            self.assertIn('execution_digest', ex['Feedback'])
            self.assertEqual(set(ex['Feedback']['execution_digest']['harness_signals']),
                             {'prompt_discipline', 'tool_friction', 'context_pressure', 'delegation_signals', 'termination_budget'})
