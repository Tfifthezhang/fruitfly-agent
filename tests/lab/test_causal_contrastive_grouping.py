"""Offline checks for domain-agnostic causal_contrastive grouping and multi-group orchestration."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from fruitfly_agent.experiments.operations.schedule import run_multi_group_proposals, select_group_positions
from fruitfly_agent.improvement.contracts.execution import ExecutionRecord
from fruitfly_agent.improvement.contracts.research import ResearchBatch
from fruitfly_agent.improvement.contracts.tasks import Resource, TaskMaterial
from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts
from fruitfly_agent.lab.improvement.grouping.methods.causal_contrastive import (
    offline_causal_profiles,
    plan_causal_contrastive,
)
from fruitfly_agent.lab.improvement.grouping.registration import normalize


def _obs(run_id: str, reward: float, outcome: str) -> dict:
    return {
        'run_id': run_id,
        'name': 'official_reward',
        'value': reward,
        'semantics': {'scope': 'execution', 'outcome': outcome},
    }


class CausalContrastiveGroupingTests(unittest.TestCase):
    def test_default_grouping_method_is_causal_contrastive(self):
        cfg = normalize({})
        self.assertEqual(cfg['settings']['method'], 'causal_contrastive')
        self.assertEqual(cfg['settings']['profile_mode'], 'offline')

    def test_continuous_reward_stratification_and_near_miss_fallback(self):
        store = MemoryArtifacts()
        tasks = []
        records = []
        observations = []
        specs = [
            ('t1', 'r1', 0.12, 'unmet', [{'step': 0, 'kind': 'toolCall', 'tool': 'bash', 'text': 'echo 1', 'call_id': 'c1'}]),
            ('t2', 'r2', 0.25, 'unmet', [{'step': 0, 'kind': 'toolCall', 'tool': 'bash', 'text': 'echo 2', 'call_id': 'c2'}]),
            ('t3', 'r3', 0.94, 'unmet', [{'step': 0, 'kind': 'toolCall', 'tool': 'write', 'text': 'out.json', 'path': 'out.json', 'call_id': 'c3'},
                                          {'step': 1, 'kind': 'toolCall', 'tool': 'read', 'text': 'out.json', 'path': 'out.json', 'call_id': 'c4'}]),
            ('t4', 'r4', 0.96, 'unmet', [{'step': 0, 'kind': 'toolCall', 'tool': 'write', 'text': 'report.xlsx', 'path': 'report.xlsx', 'call_id': 'c5'},
                                          {'step': 1, 'kind': 'toolCall', 'tool': 'bash', 'text': 'python3 -c "print(1)"', 'call_id': 'c6'}]),
        ]
        h0, s0, c0 = 'sha256:' + '1' * 64, 'sha256:' + '2' * 64, 'sha256:' + '3' * 64
        for tid, rid, reward, outcome, events in specs:
            task = TaskMaterial(tid, f'Domain task {tid} with distinct words {rid}')
            tasks.append(task)
            ev_id = store.put(json.dumps({'events': events}).encode('utf-8'))
            traj_lines = '\n'.join(
                json.dumps({'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'id': e['call_id'], 'name': e['tool'], 'arguments': {'path': e.get('path', ''), 'command': e['text']}}]}})
                for e in events
            )
            tr_id = store.put(traj_lines.encode('utf-8'))
            ident_id = store.put(json.dumps({'harness_id': h0, 'conditions_id': c0}).encode('utf-8'))
            records.append(ExecutionRecord(
                rid, tid, task.material_id, h0, s0, c0, 'completed', '',
                (Resource('evidence/events.json', ev_id, 'application/json', 'diagnostic'),
                 Resource('agent/0/reading-trajectory.jsonl', tr_id, 'text/plain', 'diagnostic'),
                 Resource('diagnostics/execution-identity.json', ident_id, 'application/json', 'diagnostic')),
            ))
            observations.append(_obs(rid, reward, outcome))
        pool = ResearchBatch(tuple(tasks), tuple(records), tuple(observations))
        settings = normalize({'settings': {'method': 'causal_contrastive', 'profile_mode': 'offline'}})['settings']
        profiles = offline_causal_profiles(pool, store.read, settings)
        strata = {e['run_id']: e['reward_stratum'] for e in profiles['entries']}
        self.assertEqual(strata['r1'], 'low_score_fail')
        self.assertEqual(strata['r3'], 'near_miss_fail')

        plan = plan_causal_contrastive(pool, profiles, store.read, settings)
        self.assertEqual(plan['method'], 'causal_contrastive')
        self.assertTrue(plan['groups'])
        g0 = plan['groups'][0]
        self.assertEqual(g0['reward_stratum'], 'low_score_fail')
        self.assertTrue(g0['support_run_ids'])

    def test_multi_group_selection_and_orchestration(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / 'group-plan.json'
            plan_path.write_text(json.dumps({
                'groups': [{'stage': 'a'}, {'stage': 'b'}, {'stage': 'c'}]
            }))
            self.assertEqual(select_group_positions(plan_path, positions=[2, 0, 2]), (2, 0))

            calls = []
            async def fake_run_stage(kind, **kwargs):
                calls.append((kind, kwargs))
                return {'kind': kind, 'alias': kwargs.get('publish_as')}

            out = asyncio.run(run_multi_group_proposals(
                [0, 1], pool_artifact='pool', alias_prefix='study', run_stage=fake_run_stage,
            ))
            self.assertEqual(len(out), 2)
            self.assertEqual(out[0]['candidate_alias'], 'study-g0-candidate')
            self.assertEqual(out[1]['candidate_alias'], 'study-g1-candidate')
            self.assertEqual(len(calls), 6)
