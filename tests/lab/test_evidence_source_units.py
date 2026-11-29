"""Semantic source units retain the actual granted coordinate namespace."""
from dataclasses import replace
import json
import unittest

from fruitfly_agent.improvement.contracts.execution import ExecutionRecord
from fruitfly_agent.improvement.contracts.tasks import Resource
from fruitfly_agent.improvement.contracts.versions import content_hash
from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts, read_source_unit


class SourceUnitTests(unittest.TestCase):
    def fixture(self, row, **fields):
        artifacts = MemoryArtifacts()
        text = json.dumps(row, ensure_ascii=False)
        identity = artifacts.put(text.encode())
        record = ExecutionRecord(
            'run-0', 'task-0', content_hash('task'), content_hash('parent'),
            content_hash('state'), content_hash('conditions'), 'completed', 'done',
            (Resource('compact.jsonl', identity),),
        )
        event = dict(event_id='event', kind='toolCall', tool_name='write', tool_call_id='call',
                     source_path='compact.jsonl', artifact_id=identity, start=0, end=len(text), **fields)
        return artifacts, record, event

    def test_inline_unicode_arguments_strip_original_provenance(self):
        artifacts, record, event = self.fixture({'message': {'content': [
            {'type': 'toolCall', 'id': 'call', 'input': {'path': '/app/Ａ.txt'}}]},
            'source': {'path': 'external/session.jsonl', 'start': 100000}})
        unit = read_source_unit(record, event, artifacts.read)
        self.assertEqual(json.loads(unit.text), {'path': '/app/Ａ.txt'})
        self.assertNotIn('external/session', unit.text)
        self.assertEqual(unit.path, 'compact.jsonl')

    def test_body_resource_has_its_own_coordinates(self):
        artifacts, record, event = self.fixture({'message': {}})
        body = '{"command":"check"}'
        identity = artifacts.put(body.encode())
        record = replace(record, artifacts=(*record.artifacts, Resource('arguments.txt', identity)))
        event.update(body_path='arguments.txt', body_artifact_id=identity)
        unit = read_source_unit(record, event, artifacts.read)
        self.assertEqual((unit.path, unit.start, unit.end, unit.text),
                         ('arguments.txt', 0, len(body), body))
        with self.assertRaisesRegex(ValueError, 'identity'):
            read_source_unit(record, event, lambda _: b'changed')

    def test_unavailable_or_truncated_body_is_not_partial_evidence(self):
        artifacts, record, event = self.fixture({'message': {'content': [
            {'type': 'toolCall', 'id': 'call', 'input': 'excerpt', 'input_truncated': True}]}})
        with self.assertRaisesRegex(ValueError, 'complete'):
            read_source_unit(record, event, artifacts.read)
        event.update(body_path='external.txt', body_artifact_id=artifacts.put(b'body'))
        with self.assertRaisesRegex(ValueError, 'grant'):
            read_source_unit(record, event, artifacts.read)

    def test_full_body_preserves_parent_call_scope_and_runtime_truncation_blocks(self):
        artifacts, record, event = self.fixture({'message': {}})
        identity = artifacts.put(b'complete arguments')
        record = replace(record, artifacts=(*record.artifacts, Resource('arguments.txt', identity)))
        event.update(body_path='arguments.txt', body_artifact_id=identity)
        unit = read_source_unit(record, event, artifacts.read)
        self.assertEqual(unit.call_scope, event['artifact_id'])
        self.assertNotEqual(unit.call_scope, unit.artifact_id)
        event['kind'] = 'toolResult'
        text = 'partial\n\n[Showing lines 1-10 of 100. Full output: /tmp/output]'
        identity = artifacts.put(text.encode())
        record = replace(record, artifacts=(*record.artifacts, Resource('output.txt', identity)))
        event.update(body_path='output.txt', body_artifact_id=identity)
        with self.assertRaisesRegex(ValueError, 'truncated'):
            read_source_unit(record, event, artifacts.read)
