"""Offline tests for the single-shot contrastive organizer."""
import json
from types import SimpleNamespace
import unittest

from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.core.data_model import AssistantMessage, TextBlock
from fruitfly_agent.core.model_stream import AssistantMessageEventStream, StreamDone
from fruitfly_agent.improvement.contracts.execution import ExecutionRecord
from fruitfly_agent.improvement.contracts.organization import OrganizationRequest
from fruitfly_agent.improvement.contracts.tasks import Resource, TaskMaterial
from fruitfly_agent.improvement.contracts.versions import canonical_json
from fruitfly_agent.improvement.stages.services import StageServices
from fruitfly_agent.lab.improvement.components.text import TextComponentAdapter
from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts
from fruitfly_agent.lab.improvement.organizer import ContrastiveOrganizer, OrganizerInstructions
from fruitfly_agent.lab.improvement.organizer.improvement import candidate_organizer
from fruitfly_agent.lab.improvement.organizer.instructions import instruction_target
from fruitfly_agent.lab.improvement.organizer.registration import normalize
from tests.support.faux_provider import FauxProvider
from tests.support.stages import proposal_fixture


class ContrastiveOrganizerTests(unittest.IsolatedAsyncioTestCase):
    def test_normalize_supports_layered_and_contrastive_exclusively(self):
        layered = normalize({})
        self.assertEqual(layered['settings']['method'], 'layered')
        contrastive = normalize({'settings': {'method': 'contrastive', 'max_events_per_member': 12}})
        self.assertEqual(contrastive['settings'], {'method': 'contrastive', 'max_events_per_member': 12})
        with self.assertRaises(ValueError):
            normalize({'settings': {'method': 'contrastive', 'extraction_policy': 'auto'}})
        with self.assertRaises(ValueError):
            normalize({'settings': {'method': 'layered', 'max_events_per_member': 12}})

        # Verify Catalog configuration_targets resolves contrastive defaults cleanly.
        from fruitfly_agent.lab.catalog import builtin_catalog, load_system_config
        from fruitfly_agent.lab.catalog.research import configuration_targets
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / 'runtime.yaml'
            cfg_path.write_text(
                'models: {file: m.yaml}\ndefault_profile: p\nprofiles:\n  p:\n    models:\n      roles:\n        executor: fake\n'
                '    I:\n      improvement-organizer:\n        inline:\n          id: improvement-organizer\n'
                '          role: I\n          implementation: improvement-organizer\n'
                '          parameters:\n            settings:\n              method: contrastive\n',
                encoding='utf-8',
            )
            (root / 'm.yaml').write_text('models:\n  fake:\n    provider: openai\n    model: fake\n', encoding='utf-8')
            cat = builtin_catalog()
            prof = load_system_config(cfg_path, catalog=cat).select('p')
            targets = configuration_targets(prof, cat, {'improvement-organizer': {'editable_fields': ['parameters.instructions.organize']}},
                                            config=AgentLoopConfig(FauxProvider(), system_prompt='system'), artifact_reader=lambda r: '', workspace=root)
            org_target = next(t for t in targets if t.component_id == 'improvement-organizer')
            fields = {f.path: f for f in org_target.describe_fields()}
            self.assertIn('Contrastive Fork Card', fields['parameters.instructions.organize'].default)

    async def test_single_shot_contrastive_fork_card_and_candidate_isolation(self):
        _, plan, _, _ = proposal_fixture()
        artifacts = MemoryArtifacts()
        t_fail = TaskMaterial('t-f1', 'Install R and build adaptive sampler')
        t_pass = TaskMaterial('t-p1', 'Query RDF graph with rdflib')
        h0 = 'sha256:' + '1' * 64
        s0 = 'sha256:' + '2' * 64
        c0 = 'sha256:' + '3' * 64

        f_traj = '\n'.join([
            json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'id': 'c1', 'name': 'bash', 'input': json.dumps({'command': 'apt-get install -y r-base', 'timeout': 600})},
            ]}}),
            json.dumps({'message': {'role': 'toolResult', 'toolCallId': 'c1', 'content': [{'type': 'text', 'text': 'E: timeout after 600s'}], 'isError': True}}),
        ]).encode('utf-8')
        p_traj = '\n'.join([
            json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'id': 'c2', 'name': 'bash', 'input': json.dumps({'command': 'timeout 20 pip install rdflib || python3 -m venv /tmp/v', 'timeout': 30})},
            ]}}),
            json.dumps({'message': {'role': 'toolResult', 'toolCallId': 'c2', 'content': [{'type': 'text', 'text': 'installed ok'}], 'isError': False}}),
        ]).encode('utf-8')

        r_fail = ExecutionRecord('run-fail', t_fail.task_id, t_fail.material_id, h0, s0, c0, 'error', '', (
            Resource('agent/0/reading-trajectory.jsonl', artifacts.put(f_traj), 'application/x-ndjson', 'trajectory'),
            Resource('diagnostics/outcome.json', artifacts.put(canonical_json({
                'agent_elapsed_seconds': 900.0, 'error': {'type': 'AgentTimeoutError', 'timed_out': True},
            }).encode('utf-8')), 'application/json', 'diagnostic'),
        ))
        r_pass = ExecutionRecord('run-pass', t_pass.task_id, t_pass.material_id, h0, s0, c0, 'completed', 'done', (
            Resource('agent/0/reading-trajectory.jsonl', artifacts.put(p_traj), 'application/x-ndjson', 'trajectory'),
            Resource('diagnostics/outcome.json', artifacts.put(canonical_json({
                'agent_elapsed_seconds': 45.0,
            }).encode('utf-8')), 'application/json', 'diagnostic'),
        ))
        obs_ref = Resource('observations.json', artifacts.put(canonical_json([
            {'run_id': 'run-pass', 'semantics': {'scope': 'execution', 'outcome': 'met'}},
        ]).encode('utf-8')), 'application/json', 'input')
        request = OrganizationRequest(
            (t_fail, t_pass), (r_fail, r_pass),
            instruction='Contrast timeout failure against passing recovery.',
            context=(obs_ref,),
        )

        provider = FauxProvider()

        def reply(view, signal=None):
            text = view.messages[-1].content
            self.assertIn('timeout=600', text)
            self.assertIn('timeout 20 pip install rdflib', text)
            marker = 'Contrastive batch dossier JSON:\n'
            dossier = json.loads(text.split(marker, 1)[1])
            cmap = {row['role']: {'path': row['path'], 'citation_id': row['citation_id']} for row in dossier['citation_map']}
            guide = {
                'schema_version': 2,
                'sections': [{
                    'title': 'Contrastive env_prerequisite fork',
                    'summary': 'Long unbounded install timeout vs short bounded probe.',
                    'sources': [cmap['dossier']],
                }],
                'findings': [{
                    'issue_id': 'F1-bounded-install-timeout',
                    'signal': 'Failure used timeout=600 while anchor bounded install at timeout=30.',
                    'facts': [{'text': 'Failure issued timeout=600 apt-get.', 'sources': [cmap['failure']]}],
                    'hypotheses': ['Bounding install timeouts enables fallback recovery.'],
                    'counterevidence': ['Anchor used timeout=30 and recovered cleanly.'],
                    'unknowns': [],
                    'run_ids': ['run-fail'],
                    'control_ids': ['run-pass'],
                    'status': 'ready_for_proposal',
                }],
            }
            async def events():
                yield StreamDone(AssistantMessage([TextBlock(json.dumps(guide))], stop_reason='stop'))
            return AssistantMessageEventStream(events())

        provider.script.append(reply)
        cfg = normalize({'settings': {'method': 'contrastive'}})
        org = ContrastiveOrganizer(
            AgentLoopConfig(provider), artifacts,
            instructions=OrganizerInstructions(**cfg['instructions']),
            options=cfg['settings'],
        )
        async with StageServices(plan) as services:
            view = await org.organize(request, services)
        self.assertEqual(len(provider.calls), 1)
        by_path = {r.path: json.loads(artifacts.read(r.artifact_id)) for r in view.resources}
        self.assertEqual(by_path['organization/findings/F1-bounded-install-timeout.json']['status'], 'ready_for_proposal')
        self.assertIn('contrastive_dossier', by_path['organization/reflection-packet.json'])

        # Candidate organizer instruction edit must instantiate ContrastiveOrganizer cleanly.
        owner = instruction_target(OrganizerInstructions(**cfg['instructions']))
        adapter = TextComponentAdapter(owner, 'improvement-instructions')
        doc = adapter.snapshot()
        import yaml
        from fruitfly_agent.improvement.contracts.components import ComponentFile
        raw = yaml.safe_load(doc.files[0].text)
        raw['parameters']['instructions']['organize'] += '\nCANDIDATE CONTRASTIVE NOTE.'
        changed = SimpleNamespace(
            component_id=doc.component_id, role=doc.role, kind=doc.kind, schema=doc.schema,
            files=(ComponentFile('parameters.yaml', yaml.safe_dump(raw)),),
        )
        trial = candidate_organizer(
            AgentLoopConfig(provider), artifacts, changed,
            baseline=OrganizerInstructions(**cfg['instructions']),
            options={'editable_fields': ['parameters.instructions.organize']},
            method_options=cfg['settings'],
        )
        self.assertIsInstance(trial, ContrastiveOrganizer)


if __name__ == '__main__':
    unittest.main()
