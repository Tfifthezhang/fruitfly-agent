"""Derived navigation and source spans preserve large immutable evidence."""
from dataclasses import replace
import json
import unittest
from fruitfly_agent.improvement.contracts.tasks import TaskMaterial,Resource
from fruitfly_agent.improvement.execution.facts import ensure_facts
from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts,EvidenceWorkspace
from fruitfly_agent.lab.improvement.evidence.indexing import organize_evidence,OVERVIEW_PATH,EVENTS_PATH
from fruitfly_agent.lab.improvement.evidence.catalog import WorkspaceEvidence
from tests.support.stages import proposal_fixture,Runner


class EvidenceIndexTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_worker_block_is_readable_before_final_submission(self):
        from types import SimpleNamespace
        from fruitfly_agent.lab.agents.subagent.contracts import ChildRequest, ExecutionIdentity
        from fruitfly_agent.lab.improvement.evidence.configuration import EvidenceSettings
        from fruitfly_agent.lab.improvement.evidence.delegation import EvidenceDelegation

        _, _, baseline, _ = proposal_fixture()
        artifacts = MemoryArtifacts()
        workspace = EvidenceWorkspace(baseline=baseline, files={'artifact.txt': b'error details'}, writable_ids=())
        delegation = EvidenceDelegation(workspace, artifacts, EvidenceSettings.from_dict({
            'delegation': {'enabled': True, 'workers': ['evidence-reader']},
        }), tools=('read',), record=lambda *args, **fields: None)
        identity = ExecutionIdentity('scope', 'reader', 'worker-run')
        request = ChildRequest(identity, 'Find the error', worker='evidence-reader', materials=('artifact.txt',))
        delegation.admit(request)
        tools = {tool.name: tool for tool in delegation.child_tools(request)}
        reading = await tools['read'].execute(SimpleNamespace(args={'path': 'artifact.txt'}))
        citation = json.loads(reading.content[0].text)['citation_id']
        await tools['save_findings'].execute(SimpleNamespace(args={
            'summary': 'Error observed', 'unknowns': [],
            'sources': [{'path': 'artifact.txt', 'citation_id': citation}],
        }))
        with self.assertRaisesRegex(ValueError, 'did not submit'):
            delegation.finalize(request, None, '')
        partial = json.loads(workspace.read('context/findings/worker-run/partial-0.json'))
        self.assertEqual(partial['status'], 'partial')
        self.assertEqual(partial['question'], 'Find the error')
        self.assertEqual(partial['source_spans'][0]['path'], 'artifact.txt')

    async def test_streaming_deltas_share_navigation_ranges_without_losing_original_text(self):
        _, plan, baseline, _ = proposal_fixture()
        artifacts = MemoryArtifacts(); task = TaskMaterial('task', 'Inspect stream')
        text = '\n'.join(json.dumps({'type': 'assistant_text_delta', 'delta': str(i)}) for i in range(100))
        record = await Runner().execute(plan, task, baseline)
        record = replace(record, artifacts=(Resource('events.jsonl', artifacts.put(text.encode()), kind='trajectory'),))
        indexed = organize_evidence(task, ensure_facts(record, artifacts), artifacts)
        value = json.loads(artifacts.read(next(r.artifact_id for r in indexed.artifacts if r.path == EVENTS_PATH)))
        self.assertEqual(len(value['events']), 1)
        event = value['events'][0]
        self.assertEqual(event['record_count'], 100)
        self.assertEqual(text[event['start']:event['end']], text)

    async def test_unicode_atif_relationships_and_torn_tail_keep_original_spans(self):
        _, plan, baseline, _ = proposal_fixture()
        artifacts = MemoryArtifacts(); task = TaskMaterial('task', 'Inspect evidence')
        native = [
            {'message': {'role': 'assistant', 'content': [
                {'type': 'text', 'text': 'A\u0085B\u2028C\u2029'},
                {'type': 'toolCall', 'id': 'call', 'name': 'bash', 'input': {}}]}},
            {'message': {'role': 'toolResult', 'toolCallId': 'call', 'content': []}}]
        text = '\r\n'.join(json.dumps(v, ensure_ascii=False) for v in native) + '\r\n{"unfinished":'
        atif = json.dumps({'schema_version': 'ATIF-v1.7', 'steps': [
            {'source': 'agent', 'tool_calls': [{'tool_call_id': 'call', 'function_name': 'bash'}],
             'observation': {'results': [{'source_call_id': 'call'}]}}]}, indent=2)
        record = await Runner().execute(plan, task, baseline)
        record = ensure_facts(replace(record, artifacts=(
            Resource('session.jsonl', artifacts.put(text.encode()), kind='trajectory'),
            Resource('trajectory.json', artifacts.put(atif.encode()), kind='trajectory'))), artifacts)
        indexed = organize_evidence(task, record, artifacts)
        index = json.loads(artifacts.read(next(r.artifact_id for r in indexed.artifacts if r.path == EVENTS_PATH)))
        self.assertFalse(index['complete'])
        self.assertEqual(index['sources'][0]['status'], 'partial')
        self.assertEqual(index['sources'][1]['format'], 'atif')
        self.assertEqual(index['sources'][1]['status'], 'indexed')
        for event in index['events']:
            source = text if event['source_path'] == 'session.jsonl' else atif
            self.assertIsInstance(json.loads(source[event['start']:event['end']]), dict)
            if event['kind'] == 'toolResult':
                self.assertEqual(event['tool_name'], 'bash')
                self.assertEqual(event['relationship_status'], 'matched')
        augmented = replace(indexed, artifacts=(*indexed.artifacts,
            Resource('extra.txt', artifacts.put(b'extra'), kind='diagnostic')))
        rebuilt = organize_evidence(task, augmented, artifacts)
        old = next(r for r in indexed.artifacts if r.path == OVERVIEW_PATH)
        new = next(r for r in rebuilt.artifacts if r.path == OVERVIEW_PATH)
        self.assertNotEqual(old.artifact_id, new.artifact_id)

    async def test_navigation_is_rebuildable_and_originals_are_unchanged(self):
        _,plan,baseline,_=proposal_fixture();artifacts=MemoryArtifacts();task=TaskMaterial('task','Finish')
        data='\n'.join(json.dumps({'event':'tool','data':{'elapsed_seconds':v},'message':{'role':'toolResult','is_error':False}})for v in (1,318))
        original=artifacts.put(data.encode())
        record=await Runner().execute(plan,task,baseline)
        record=replace(record,artifacts=(Resource('session.jsonl',original,'application/json','trajectory'),))
        record=ensure_facts(record,artifacts)
        indexed=organize_evidence(task,record,artifacts)
        self.assertEqual(indexed,organize_evidence(task,indexed,artifacts))
        self.assertEqual(indexed,organize_evidence(task,record,artifacts))
        self.assertEqual(artifacts.read(original),data.encode())
        rows=json.loads(artifacts.read(next(r.artifact_id for r in indexed.artifacts if r.path==EVENTS_PATH)))
        self.assertEqual(len(rows['events']),2)
        for row in rows['events']:self.assertTrue(json.loads(data[row['start']:row['end']]))
        self.assertTrue(any(r.path==OVERVIEW_PATH for r in indexed.artifacts))

    async def test_cross_file_search_pages_cover_hidden_failure_without_whole_file_citation(self):
        _,_,baseline,_=proposal_fixture()
        text='ok\n'*10000+'compiler error hidden by echo\n'
        workspace=EvidenceWorkspace(baseline=baseline,files={'first.txt':text.encode(),'second.txt':b'compiler error again'},writable_ids=())
        reader=WorkspaceEvidence(workspace)
        page=reader.search('compiler error',limit=1)
        self.assertEqual(len(page['matches']),1);self.assertIsNotNone(page['next_cursor'])
        match=page['matches'][0]
        self.assertIn('hidden by echo',match['text'])
        self.assertIn(match['citation_id'],workspace.provided_ids)
        self.assertNotIn(match['artifact_id'],workspace.provided_ids)
        tail=reader.search('compiler error',limit=1,cursor=page['next_cursor'])
        self.assertEqual(tail['matches'][0]['path'],'second.txt')
        with self.assertRaises(ValueError):reader.search('different',cursor=page['next_cursor'])

    async def test_catalog_pages_are_navigation_not_evidence_supply(self):
        _,_,baseline,_=proposal_fixture()
        workspace=EvidenceWorkspace(baseline=baseline,files={'a':b'0123456789','b':b'other'},writable_ids=())
        reader=WorkspaceEvidence(workspace)
        result=reader.catalog(limit=1)
        self.assertIsNotNone(result['next_cursor']);self.assertEqual(workspace.provided_ids,set())
        page=reader.read('a',offset=3,limit=2)
        self.assertEqual((page['start'],page['end'],page['text'],page['next_offset']),(3,5,'34',5))
        with self.assertRaises(ValueError):reader.search('x',paths=('outside',))

    async def test_event_directory_decodes_native_payload_without_modifying_original(self):
        _, plan, baseline, _ = proposal_fixture()
        artifacts = MemoryArtifacts()
        task = TaskMaterial('task', 'Inspect failures')
        raw = json.dumps({'kind': 'tool-finished', 'position': {'sequence': 1},
                          'payload_json': json.dumps({'tool_name': 'bash', 'is_error': True,
                                                       'elapsed_seconds': 318})})
        record = await Runner().execute(plan, task, baseline)
        record = replace(record, artifacts=(Resource('events.jsonl', artifacts.put(raw.encode()),
                                                       'application/json', 'trajectory'),))
        indexed = organize_evidence(task, ensure_facts(record, artifacts), artifacts)
        index = json.loads(artifacts.read(next(r.artifact_id for r in indexed.artifacts if r.path == EVENTS_PATH)))
        event = index['events'][0]
        self.assertEqual((event['kind'], event['tool_name'], event['is_error'], event['elapsed_seconds']),
                         ('tool-finished', 'bash', True, 318))
        self.assertEqual(raw[event['start']:event['end']], raw)

    async def test_read_and_search_share_cumulative_supply_and_stop_before_scanning(self):
        _, _, baseline, _ = proposal_fixture()
        workspace = EvidenceWorkspace(baseline=baseline, files={'a': b'0123456789', 'b': b'0123456789'}, writable_ids=())
        reader = WorkspaceEvidence(workspace, settings={'supply': {'max_characters': 5, 'max_pages': 2}})
        page = reader.read('a', limit=3)
        self.assertEqual(page['text'], '012')
        matches = reader.search('012', paths=('b',))
        self.assertEqual(matches['matches'][0]['text'], '01')
        self.assertEqual(reader.supplied_characters, 5)
        from unittest.mock import patch
        with patch.object(workspace, 'read', side_effect=AssertionError('exhausted search scanned files')):
            self.assertEqual(reader.read('b')['status'], 'budget_exhausted')
            self.assertEqual(reader.search('012')['status'], 'budget_exhausted')

    async def test_search_matches_share_one_response_allowance_with_exact_citations(self):
        _, _, baseline, _ = proposal_fixture()
        workspace = EvidenceWorkspace(baseline=baseline,
            files={str(i): b'observed failure' for i in range(8)}, writable_ids=())
        reader = WorkspaceEvidence(workspace, settings={'supply': {'max_pages': 2}})
        result = reader.search('failure')
        self.assertEqual(len(result['matches']), 8)
        self.assertEqual(reader.supplied_pages, 1)
        for match in result['matches']:
            self.assertIn(match['citation_id'], workspace.provided_paths[match['path']])
        self.assertEqual(reader.read('0')['text'], 'observed failure')
        self.assertEqual(reader.search('failure')['status'], 'budget_exhausted')

    async def test_role_reserves_output_before_calling_provider(self):
        from types import SimpleNamespace
        import asyncio
        from fruitfly_agent.core.config import AgentLoopConfig
        from fruitfly_agent.lab.improvement.evidence.session import EvidenceSession
        from tests.support.faux_provider import FauxProvider
        _, _, baseline, _ = proposal_fixture()
        provider = FauxProvider()
        workspace = EvidenceWorkspace(baseline=baseline, files={}, writable_ids=())
        services = SimpleNamespace(check=lambda: None, observe=lambda *args: None,
            record=lambda *args, **kwargs: None, signal=asyncio.Event())
        with self.assertRaisesRegex(RuntimeError, 'context_budget_exhausted'):
            await EvidenceSession(AgentLoopConfig(provider, context_window=100, max_tokens=100), None).session(
                'Inspect evidence', workspace, services)
        self.assertEqual(provider.calls, [])

    async def test_event_read_expands_only_a_granted_body(self):
        from types import SimpleNamespace
        from fruitfly_agent.lab.improvement.evidence.tools import evidence_tools

        _, _, baseline, _ = proposal_fixture()
        artifacts = MemoryArtifacts()
        body = ('界' * 2000 + 'tail-only failure').encode()
        event = {'event_id': 'fixture-event', 'body_path': 'body.txt',
                 'body_artifact_id': artifacts.put(body)}
        workspace = EvidenceWorkspace(baseline=baseline, files={
            EVENTS_PATH: json.dumps({'events': [event]}).encode(),
            'body.txt': body,
        }, writable_ids=())
        read = next(tool for tool in evidence_tools(workspace) if tool.name == 'read')
        request = SimpleNamespace(args={'path': EVENTS_PATH, 'event_id': event['event_id'],
                                        'offset': 2000})
        response = await read.execute(request)
        self.assertEqual(json.loads(response.content[0].text)['text'], 'tail-only failure')
        request.args['event_id'] = 'outside-group'
        with self.assertRaisesRegex(ValueError, 'outside the selected index'):
            await read.execute(request)

    async def test_organize_evidence_builds_five_dimension_digest_and_import_health(self):
        from fruitfly_agent.lab.improvement.evidence.digest import DIGEST_PATH, build_import_health
        _, plan, baseline, _ = proposal_fixture()
        artifacts = MemoryArtifacts()
        t_good = TaskMaterial('t-good', 'Write and check output')
        t_empty = TaskMaterial('t-empty', 'Empty failure')
        rows = [
            json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'id': 'w1', 'name': 'write', 'input': json.dumps({'path': '/app/out.txt', 'content': 'ok'})},
            ]}}),
            json.dumps({'message': {'role': 'toolResult', 'toolCallId': 'w1', 'content': [{'type': 'text', 'text': 'wrote'}]}}),
            json.dumps({'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'id': 'v1', 'name': 'bash', 'input': json.dumps({'command': 'pytest -q'})},
            ]}}),
            json.dumps({'message': {'role': 'toolResult', 'toolCallId': 'v1', 'isError': True,
                                    'content': [{'type': 'text', 'text': 'exit code 1'}]}}),
        ]
        raw_trace = '\n'.join(rows).encode('utf-8')
        rec_good = await Runner().execute(plan, t_good, baseline)
        rec_good = replace(rec_good, artifacts=(
            Resource('agent/0/reading-trajectory.jsonl', artifacts.put(raw_trace), 'application/x-ndjson', 'trajectory'),
        ))
        rec_good = organize_evidence(t_good, ensure_facts(rec_good, artifacts), artifacts)
        dig_res = next(r for r in rec_good.artifacts if r.path == DIGEST_PATH)
        dig = json.loads(artifacts.read(dig_res.artifact_id))
        self.assertEqual(dig['kind'], 'execution-digest-v1')
        self.assertTrue(dig['usable_for_grouping'])
        self.assertEqual(
            set(dig['harness_signals']),
            {'prompt_discipline', 'tool_friction', 'context_pressure', 'delegation_signals', 'termination_budget'},
        )
        self.assertTrue(dig['harness_signals']['prompt_discipline']['has_post_write_check'])
        self.assertEqual(dig['harness_signals']['tool_friction']['error_count'], 1)
        self.assertIn('agent/0/reading-trajectory.jsonl', dig['locators'])

        rec_empty = replace(await Runner().execute(plan, t_empty, baseline), status='error', artifacts=())
        rec_empty = organize_evidence(t_empty, ensure_facts(rec_empty, artifacts), artifacts)
        health = build_import_health((t_good, t_empty), (rec_good, rec_empty), (), artifacts.read)
        self.assertEqual(health['usable_for_grouping'], 1)
        self.assertEqual(health['low_signal_or_empty'], 1)
