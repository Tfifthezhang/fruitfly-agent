"""Organizer I changes the actual reading guide while retaining original grants."""
from dataclasses import replace
import json
import unittest
from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.core.data_model import AssistantMessage, TextBlock
from fruitfly_agent.core.model_stream import AssistantMessageEventStream, StreamDone
from fruitfly_agent.improvement.contracts.organization import OrganizationRequest
from fruitfly_agent.improvement.contracts.tasks import TaskMaterial
from fruitfly_agent.improvement.stages.services import StageServices
from fruitfly_agent.lab.improvement.organizer import LayeredOrganizer, OrganizerInstructions
from fruitfly_agent.lab.improvement.organizer.improvement import candidate_organizer
from fruitfly_agent.lab.improvement.organizer.instructions import instruction_target
from fruitfly_agent.lab.improvement.components.text import TextComponentAdapter
from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts
from tests.support.faux_provider import FauxProvider
from tests.support.stages import proposal_fixture, Runner
from tests.support.configuration import with_component_text, component_text


class OrganizerTests(unittest.IsolatedAsyncioTestCase):
    async def test_stage_supplies_official_observations_to_organizer(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from fruitfly_agent.lab.improvement.stages.organize import organize
        from fruitfly_agent.improvement.contracts.stages import StageInputs
        from fruitfly_agent.improvement.contracts.organization import EvidenceView
        from fruitfly_agent.improvement.contracts.tasks import Resource
        _, plan, _, _ = proposal_fixture()
        artifacts = MemoryArtifacts()
        observation = {'run_id': 'execution', 'name': 'official_reward',
            'value': {'reward': 1.0}}
        def put(path, value, kind='diagnostic'):
            return Resource(path, artifacts.put(json.dumps(value).encode()),
                'application/json', kind)
        worker = SimpleNamespace(organize=AsyncMock(return_value=EvidenceView((), (), 'fixture', 'fixture')))
        ports = SimpleNamespace(organizer=worker, put=put,
            input_batch=lambda resources: SimpleNamespace(tasks=(TaskMaterial('task', 'Inspect'),), records=(), observations=(observation,)),
            create_services=lambda: StageServices(plan))
        await organize(ports, SimpleNamespace(parameters={}), StageInputs())
        request = worker.organize.call_args.args[0]
        resource = next(r for r in request.context if r.path == 'observations.json')
        self.assertEqual([observation], json.loads(artifacts.read(resource.artifact_id)))

    async def test_readable_batch_and_authorized_i_candidate_reach_actual_model(self):
        _, plan, baseline, _ = proposal_fixture()
        artifacts = MemoryArtifacts()
        task = TaskMaterial('task', 'Supply the fixture output')
        record = await Runner().execute(plan, task, baseline)
        request = OrganizationRequest((task,), (record,), instruction='Keep the guide compact for this invocation.')
        provider = FauxProvider()
        def answer(view, signal=None):
            self.assertIn('Invocation requirements:\nKeep the guide compact for this invocation.', view.system_prompt)
            tool_result = json.loads(view.messages[-1].text)
            source = {'path': 'context/batch.json', 'citation_id': tool_result['citation_id']}
            guide = {'schema_version': 2, 'findings': [{'issue_id': 'missing-diagnostics', 'signal': 'Unknown execution diagnostics',
                'facts': [{'text': 'One retained execution', 'sources': [source]}], 'hypotheses': ['Collection may be incomplete'],
                'counterevidence': [], 'unknowns': [{'question': 'Terminal reason?', 'materials': [], 'availability': 'unknown'}],
                'run_ids': [record.run_id], 'control_ids': [], 'status': 'needs_evidence'}], 'sections': [{'title': 'Candidate view' if 'CANDIDATE GUIDE' in view.system_prompt else 'Task view',
                'summary': 'One retained execution; inspect the output.',
                'sources': [{'path': 'context/batch.json', 'citation_id': tool_result['citation_id']}]}]}
            async def events():
                yield StreamDone(AssistantMessage([TextBlock(json.dumps(guide))], stop_reason='stop'))
            return AssistantMessageEventStream(events())
        owner = instruction_target()
        adapter = TextComponentAdapter(owner, 'improvement-instructions')
        document = adapter.snapshot()
        import yaml
        from fruitfly_agent.improvement.contracts.components import ComponentFile
        values = yaml.safe_load(document.files[0].text)
        values['parameters']['instructions']['organize'] = 'CANDIDATE GUIDE: organize only a readable task guide.'
        changed = replace(document, files=(ComponentFile('parameters.yaml', yaml.safe_dump(values)),))
        trial = candidate_organizer(AgentLoopConfig(provider), artifacts, changed,
            options={'editable_fields': ['parameters.instructions.organize']})
        titles = []
        for organizer in (LayeredOrganizer(AgentLoopConfig(provider), artifacts), trial):
            provider.respond_tool_call('read', {'path': 'context/batch.json'})
            provider.script.append(answer)
            async with StageServices(plan) as services:
                view = await organizer.organize(request, services)
                guide = next(r for r in view.resources if r.path == 'organization/guide.json')
                document = json.loads(artifacts.read(guide.artifact_id))
                titles.append(document['sections'][0]['title'])
                self.assertEqual('missing-diagnostics', document['findings'][0]['issue_id'])
                retained = {resource.path: json.loads(artifacts.read(resource.artifact_id)) for resource in view.resources}
                self.assertEqual(2, retained['organization/index.json']['schema_version'])
                self.assertEqual(1, retained['organization/coverage.json']['selected_count'])
                self.assertIn('context/batch.json', retained['organization/coverage.json']['direct_reading']['paths'])
                detail = retained['organization/findings/missing-diagnostics.json']
                self.assertEqual('One retained execution', detail['facts'][0]['text'])
                self.assertEqual('needs_evidence', detail['status'])
                self.assertTrue(any(fields.get('role') == 'organizer' for _, fields in services.events))
        self.assertEqual(titles, ['Task view', 'Candidate view'])
        self.assertEqual(record.output, '\n'.join(c.files[0].text for c in baseline.components))
        self.assertTrue(all('write_file' not in row['tools'] for row in provider.calls))


    def test_extraction_budget_is_cumulative_and_preserves_synthesis_reserve(self):
        from fruitfly_agent.lab.improvement.evidence.access import EvidenceAccess
        from fruitfly_agent.lab.improvement.evidence.budget import extraction_limits
        from fruitfly_agent.lab.improvement.evidence.configuration import EvidenceSettings
        settings = EvidenceSettings.from_dict({'supply': {'max_characters': 100, 'max_pages': 10}})
        parent = EvidenceAccess()
        for _ in range(2):
            child = EvidenceAccess(budget=parent.budget, limits=extraction_limits(settings, parent.budget))
            count = min(30, child.remaining_characters(100))
            child.supply_characters += count
            child.supply_responses += min(3, child.remaining_responses(10))
        self.assertEqual(50, parent.supply_characters)
        self.assertEqual(5, parent.supply_responses)
        child = EvidenceAccess(budget=parent.budget, limits=extraction_limits(settings, parent.budget))
        self.assertEqual(0, child.remaining_characters(100))
        self.assertEqual(50, parent.remaining_characters(100))
        self.assertEqual(5, parent.remaining_responses(10))

    async def test_seed_sources_have_real_citations_and_empty_guide_is_rejected(self):
        _, plan, baseline, _ = proposal_fixture()
        task = TaskMaterial('task', 'Inspect retained evidence')
        record = await Runner().execute(plan, task, baseline)
        provider = FauxProvider()
        provider.respond_text(json.dumps({'schema_version': 2, 'sections': [], 'findings': []}))
        def answer(view, signal=None):
            # The initial source delivery is retained across the rejected final handoff.
            initial = next(m.content for m in view.messages if getattr(m, 'role', '') == 'user')
            packet = json.loads(initial)['initial_evidence']
            page = packet['sources'][0]
            source = {'path': page['path'], 'citation_id': page['citation_id']}
            self.assertIn('nonempty evidence', view.messages[-1].content)
            guide = {'schema_version': 2, 'sections': [{'title': 'Scope',
                'summary': 'One retained case; fault attribution remains unknown.', 'sources': [source]}], 'findings': []}
            async def events():
                yield StreamDone(AssistantMessage([TextBlock(json.dumps(guide))], stop_reason='stop'))
            return AssistantMessageEventStream(events())
        provider.script.append(answer)
        artifacts = MemoryArtifacts()
        async with StageServices(plan) as services:
            result = await LayeredOrganizer(AgentLoopConfig(provider), artifacts).organize(
                OrganizationRequest((task,), (record,)), services)
        guide = next(r for r in result.resources if r.path == 'organization/guide.json')
        self.assertTrue(json.loads(artifacts.read(guide.artifact_id))['sections'])
        self.assertEqual(2, len(provider.calls))
