"""Offline tests for 4-stage contrastive trajectory batching."""
import asyncio
import json
from types import SimpleNamespace
import unittest

from fruitfly_agent.improvement.contracts.research import ResearchBatch
from fruitfly_agent.improvement.contracts.execution import ExecutionRecord
from fruitfly_agent.improvement.contracts.tasks import Resource, TaskMaterial
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts
from fruitfly_agent.lab.improvement.grouping.improvement import GroupingTarget, candidate_group
from fruitfly_agent.lab.improvement.grouping.methods.coding_causal_contrastive import (
    PROFILE_KIND,
    StageContrastiveProfiler,
    classify_outcome,
    offline_stage_profiles,
    parse_stage_reply,
    plan_stage_contrastive,
)
from fruitfly_agent.lab.improvement.grouping.publication import compose
from fruitfly_agent.lab.improvement.grouping.registration import normalize
from fruitfly_agent.lab.improvement.stages.group import group as group_stage


def _make_record(artifacts: MemoryArtifacts, run_id: str, task: TaskMaterial, status: str,
                 trajectory_rows: list[dict], *, output: str = '',
                 identity: dict | None = None, termination: dict | None = None):
    res = []
    if trajectory_rows:
        jsonl = '\n'.join(json.dumps(r) for r in trajectory_rows).encode('utf-8')
        res.append(Resource('agent/0/reading-trajectory.jsonl', artifacts.put(jsonl), 'application/x-ndjson', 'trajectory'))
    h0 = 'sha256:' + '1' * 64
    s0 = 'sha256:' + '3' * 64
    c0 = 'sha256:' + '2' * 64
    ident = identity or {'harness_id': h0, 'conditions_id': c0}
    res.append(Resource('diagnostics/execution-identity.json',
                        artifacts.put(canonical_json(ident).encode('utf-8')), 'application/json', 'diagnostic'))
    if termination:
        res.append(Resource('diagnostics/termination.json',
                            artifacts.put(canonical_json(termination).encode('utf-8')), 'application/json', 'diagnostic'))
    return ExecutionRecord(run_id, task.task_id, task.material_id, h0, s0, c0, status, output, tuple(res))


def _make_pool():
    art = MemoryArtifacts()
    tasks = (
        TaskMaterial('t-fail-a', 'Build python cython audio codec package and verify tests'),
        TaskMaterial('t-fail-b', 'Compile rust database parser engine and run cargo suite'),
        TaskMaterial('t-fail-c', 'Build python cython audio filter package and verify'),
        TaskMaterial('t-pass-env', 'Install linux compiler toolchain and verify binary build'),
        TaskMaterial('t-fail-to1', 'Optimize matrix solver loop across large inputs'),
        TaskMaterial('t-fail-to2', 'Search regex chess move generator until optimal'),
        TaskMaterial('t-pass-to', 'Run bounded search with explicit deadline convergence'),
        TaskMaterial('t-other', 'Crash before any action'),
    )
    by_id = {t.task_id: t for t in tasks}
    records = (
        _make_record(art, 'r-fa', by_id['t-fail-a'], 'completed', [
            {'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'name': 'bash', 'arguments': {'command': 'pip install cython && make'}}]}},
            {'message': {'role': 'toolResult', 'content': [{'type': 'text', 'text': 'error: gcc failed exit code 1'}], 'isError': True}},
        ]),
        _make_record(art, 'r-fb', by_id['t-fail-b'], 'completed', [
            {'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'name': 'bash', 'arguments': {'command': 'cargo build'}}]}},
            {'message': {'role': 'toolResult', 'content': [{'type': 'text', 'text': 'error: linker failed exit code 1'}], 'isError': True}},
        ]),
        _make_record(art, 'r-fc', by_id['t-fail-c'], 'completed', [
            {'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'name': 'bash', 'arguments': {'command': 'pip install cython && make'}}]}},
            {'message': {'role': 'toolResult', 'content': [{'type': 'text', 'text': 'error: build failed'}], 'isError': True}},
        ]),
        _make_record(art, 'r-pe', by_id['t-pass-env'], 'completed', [
            {'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'name': 'bash', 'arguments': {'command': 'apt-get install -y gcc && make && make test'}}]}},
            {'message': {'role': 'toolResult', 'content': [{'type': 'text', 'text': 'all tests passed'}], 'isError': False}},
        ]),
        _make_record(art, 'r-to1', by_id['t-fail-to1'], 'error', [
            {'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'name': 'bash', 'arguments': {'command': 'python3 solve.py'}}]}},
        ], termination={'exception': 'AgentTimeoutError'}),
        _make_record(art, 'r-to2', by_id['t-fail-to2'], 'error', [
            {'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'name': 'bash', 'arguments': {'command': 'python3 chess.py'}}]}},
        ], termination={'exception': 'AgentTimeoutError'}),
        _make_record(art, 'r-pto', by_id['t-pass-to'], 'completed', [
            {'message': {'role': 'assistant', 'content': [{'type': 'toolCall', 'name': 'bash', 'arguments': {'command': 'python3 run.py --limit 10'}}]}},
        ]),
        _make_record(art, 'r-oth', by_id['t-other'], 'error', [], output='crash'),
    )
    observations = (
        {'run_id': 'r-fa', 'semantics': {'scope': 'execution', 'outcome': 'unmet'}},
        {'run_id': 'r-fb', 'semantics': {'scope': 'execution', 'outcome': 'unmet'}},
        {'run_id': 'r-fc', 'semantics': {'scope': 'execution', 'outcome': 'unmet'}},
        {'run_id': 'r-pe', 'semantics': {'scope': 'execution', 'outcome': 'met'}},
        {'run_id': 'r-pto', 'semantics': {'scope': 'execution', 'outcome': 'met'}},
    )
    return ResearchBatch(tasks, records, observations), art


class StageContrastiveGroupingTests(unittest.TestCase):
    def test_normalize_and_validation(self):
        cfg = normalize({'settings': {'method': 'coding_causal_contrastive'}})
        self.assertEqual(cfg['settings']['method'], 'coding_causal_contrastive')
        self.assertEqual(cfg['settings']['failures_per_group'], 2)
        self.assertTrue(cfg['settings']['allow_anchor_reuse'])
        self.assertEqual(cfg['settings']['similarity_weight'], 2)
        self.assertIn('profile', cfg['instructions'])
        with self.assertRaises(ValueError):
            normalize({'settings': {'method': 'coding_causal_contrastive', 'batch_size': 3}})
        with self.assertRaises(ValueError):
            normalize({'settings': {'method': 'coding_causal_contrastive', 'failures_per_group': 1}})
        with self.assertRaises(ValueError):
            normalize({'settings': {'method': 'fixed', 'failures_per_group': 2}})

    def test_parse_stage_reply_tolerates_fences(self):
        raw = '```json\n{"primary_stage":"mod_verification","sub_mechanism":"Missing Final Check!","stage_triggers":["mod_verification","env_prerequisite"],"role_summary":"Edited file without running tests.","confidence":"high"}\n```'
        parsed = parse_stage_reply(raw)
        self.assertEqual(parsed['primary_stage'], 'mod_verification')
        self.assertEqual(parsed['sub_mechanism'], 'missing_final_check')
        self.assertEqual(parsed['stage_triggers'], ['mod_verification', 'env_prerequisite'])
        with self.assertRaises(ValueError):
            parse_stage_reply('{"primary_stage":"bogus"}')

    def test_outcome_classification_retains_timeouts(self):
        pool, art = _make_pool()
        by_id = {r.run_id: r for r in pool.records}
        self.assertEqual(classify_outcome(pool, by_id['r-pe'], art.read)[0], 'pass')
        self.assertEqual(classify_outcome(pool, by_id['r-fa'], art.read)[0], 'terminal_fail')
        self.assertEqual(classify_outcome(pool, by_id['r-to1'], art.read)[0], 'timeout')
        self.assertEqual(classify_outcome(pool, by_id['r-oth'], art.read)[0], 'error')

    def test_contrastive_pairing_prefers_cross_domain_and_attaches_anchor(self):
        pool, art = _make_pool()
        settings = normalize({'settings': {'method': 'coding_causal_contrastive', 'profile_mode': 'offline', 'similarity_weight': 6}})['settings']
        # Construct clean stage profiles to verify exact algorithm behavior.
        stage_profiles = {
            'kind': PROFILE_KIND,
            'protocol': 'stage-contrastive-v1',
            'scope_id': offline_stage_profiles(pool, art.read, settings)['scope_id'],
            'producer': {'mode': 'supplied'},
            'entries': [
                {'run_id': 'r-fa', 'task_id': 't-fail-a', 'task_name': 'fail-a', 'outcome_type': 'terminal_fail',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_failure', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'cython build failed', 'confidence': 'high'},
                {'run_id': 'r-fb', 'task_id': 't-fail-b', 'task_name': 'fail-b', 'outcome_type': 'terminal_fail',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_failure', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'cargo build failed', 'confidence': 'high'},
                {'run_id': 'r-fc', 'task_id': 't-fail-c', 'task_name': 'fail-c', 'outcome_type': 'terminal_fail',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_failure', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'cython filter build failed', 'confidence': 'high'},
                {'run_id': 'r-pe', 'task_id': 't-pass-env', 'task_name': 'pass-env', 'outcome_type': 'pass',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_setup', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'installed gcc and verified build', 'confidence': 'high'},
                {'run_id': 'r-to1', 'task_id': 't-fail-to1', 'task_name': 'to1', 'outcome_type': 'timeout',
                 'primary_stage': 'termination_budget', 'sub_mechanism': 'runaway_loop', 'stage_triggers': ['termination_budget'],
                 'role_summary': 'timed out optimizing', 'confidence': 'high'},
                {'run_id': 'r-to2', 'task_id': 't-fail-to2', 'task_name': 'to2', 'outcome_type': 'timeout',
                 'primary_stage': 'termination_budget', 'sub_mechanism': 'runaway_loop', 'stage_triggers': ['termination_budget'],
                 'role_summary': 'timed out searching', 'confidence': 'high'},
                {'run_id': 'r-pto', 'task_id': 't-pass-to', 'task_name': 'pass-to', 'outcome_type': 'pass',
                 'primary_stage': 'termination_budget', 'sub_mechanism': 'bounded_loop', 'stage_triggers': ['termination_budget'],
                 'role_summary': 'converged within budget', 'confidence': 'high'},
                {'run_id': 'r-oth', 'task_id': 't-other', 'task_name': 'other', 'outcome_type': 'error',
                 'primary_stage': 'other', 'sub_mechanism': 'crash', 'stage_triggers': [],
                 'role_summary': 'crashed immediately', 'confidence': 'low'},
            ],
        }
        plan = plan_stage_contrastive(pool, stage_profiles, art.read, settings)
        self.assertEqual(plan['complete_contrast_groups'], 2)
        env_group = next(g for g in plan['groups'] if g['stage'] == 'env_prerequisite')
        # r-fa and r-fc share "python cython audio package"; cross-domain selection must pair r-fb with one of them.
        self.assertIn('r-fb', env_group['run_ids'])
        self.assertEqual(env_group['support_run_ids'], ['r-pe'])
        self.assertTrue(env_group['template_complete'])
        # Leftover singleton in env_prerequisite + r-oth go to residual_run_ids.
        self.assertIn('r-oth', plan['residual_run_ids'])
        self.assertEqual(len(plan['residual_run_ids']), 2)

        to_group = next(g for g in plan['groups'] if g['stage'] == 'termination_budget')
        self.assertEqual(set(to_group['run_ids']), {'r-to1', 'r-to2'})
        self.assertEqual(to_group['support_run_ids'], ['r-pto'])

    def test_improvement_target_and_candidate_execution(self):
        pool, art = _make_pool()
        baseline = normalize({'settings': {'method': 'coding_causal_contrastive', 'profile_mode': 'offline', 'similarity_weight': 0}})
        target = GroupingTarget(baseline)
        fields = target.describe_fields()
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0].path, 'parameters.settings.similarity_weight')

        from fruitfly_agent.lab.improvement.components.text import TextComponentAdapter
        from tests.support.configuration import component_parameters, with_component_parameters
        adapter = TextComponentAdapter(target, target.component_kind)
        document = adapter.snapshot()
        params = component_parameters(document)
        params['settings']['similarity_weight'] = 12
        changed = with_component_parameters(document, params)
        _, d_base = compose(pool, 'sha256:' + '0' * 64, baseline['settings'], 0, None, read_bytes=art.read)
        _, d_cand = candidate_group(pool, 'sha256:' + '0' * 64, baseline, changed,
                                    options={'editable_fields': ['parameters.settings.similarity_weight']},
                                    position=0, read_bytes=art.read)
        self.assertNotEqual(d_base['policy_id'], d_cand['policy_id'])
        self.assertEqual(baseline['settings']['similarity_weight'], 0)

        # Forbidden field edit must fail.
        bad = json.loads(target.snapshot().text)
        bad['settings']['allow_anchor_reuse'] = False
        with self.assertRaises(ValueError):
            target.validate_change(canonical_json(bad), {'editable_fields': ['parameters.settings.similarity_weight']})

    def test_adaptive_sizing_and_input_json_decoding(self):
        pool, art = _make_pool()
        settings = normalize({
            'settings': {
                'method': 'coding_causal_contrastive',
                'profile_mode': 'offline',
                'sizing_mode': 'adaptive',
                'max_failures': 3,
                'max_anchors': 2,
                'min_marginal_gain': 0.0,
                'similarity_weight': 6,
            }
        })['settings']
        # Verify reading-trajectory.jsonl `input` JSON string decoding + multi-write isolation signal.
        rec = _make_record(art, 'r-iso', pool.tasks[0], 'completed', [
            {'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'name': 'bash', 'input': json.dumps({'command': 'python3 gen.py > /app/output.toml', 'timeout': 30})},
            ]}},
            {'message': {'role': 'assistant', 'content': [
                {'type': 'toolCall', 'name': 'bash', 'input': json.dumps({'command': 'python3 stress_test.py > /app/output.toml'})},
            ]}},
        ])
        from fruitfly_agent.lab.improvement.grouping.methods.coding_causal_contrastive.digest import extract_digest_for_pool
        dig = extract_digest_for_pool(pool, pool.tasks[0], rec, art.read)
        self.assertTrue(dig['features']['multi_write_deliverable'])
        self.assertIn('/app/output.toml', dig['features']['repeated_write_paths'])
        self.assertIn('timeout=30', dig['compact_text'])
        self.assertEqual(dig['offline_profile']['primary_stage'], 'delivery_isolation')

        # Adaptive expansion: when an orthogonal third failure and a second distinct anchor exist, expand up to (3, 2).
        new_fc = TaskMaterial('t-fail-c', 'Configure ocaml opam dune solver environment')
        from dataclasses import replace as dc_replace
        pool = ResearchBatch(
            tuple(new_fc if t.task_id == 't-fail-c' else t for t in pool.tasks),
            tuple(dc_replace(r, material_id=new_fc.material_id) if r.run_id == 'r-fc' else r for r in pool.records),
            pool.observations,
        )
        stage_profiles = {
            'kind': PROFILE_KIND,
            'protocol': 'stage-contrastive-v1',
            'scope_id': offline_stage_profiles(pool, art.read, settings)['scope_id'],
            'producer': {'mode': 'supplied'},
            'entries': [
                {'run_id': 'r-fa', 'task_id': 't-fail-a', 'task_name': 'fail-a', 'outcome_type': 'terminal_fail',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_failure', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'cython build failed', 'confidence': 'high'},
                {'run_id': 'r-fb', 'task_id': 't-fail-b', 'task_name': 'fail-b', 'outcome_type': 'terminal_fail',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_failure', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'cargo build failed', 'confidence': 'high'},
                {'run_id': 'r-fc', 'task_id': 't-fail-c', 'task_name': 'fail-c', 'outcome_type': 'terminal_fail',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_failure', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'opam dune failed', 'confidence': 'high'},
                {'run_id': 'r-pe', 'task_id': 't-pass-env', 'task_name': 'pass-env', 'outcome_type': 'pass',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'build_setup', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'installed gcc and verified build', 'confidence': 'high'},
                {'run_id': 'r-pto', 'task_id': 't-pass-to', 'task_name': 'pass-to', 'outcome_type': 'pass',
                 'primary_stage': 'env_prerequisite', 'sub_mechanism': 'dependency_fallback', 'stage_triggers': ['env_prerequisite'],
                 'role_summary': 'switched dependency cleanly', 'confidence': 'high'},
                {'run_id': 'r-to1', 'task_id': 't-fail-to1', 'task_name': 'to1', 'outcome_type': 'timeout',
                 'primary_stage': 'termination_budget', 'sub_mechanism': 'zero_write_exploration_timeout', 'stage_triggers': ['termination_budget'],
                 'role_summary': 'timed out', 'confidence': 'high'},
                {'run_id': 'r-to2', 'task_id': 't-fail-to2', 'task_name': 'to2', 'outcome_type': 'timeout',
                 'primary_stage': 'termination_budget', 'sub_mechanism': 'zero_write_exploration_timeout', 'stage_triggers': ['termination_budget'],
                 'role_summary': 'timed out', 'confidence': 'high'},
                {'run_id': 'r-oth', 'task_id': 't-other', 'task_name': 'other', 'outcome_type': 'error',
                 'primary_stage': 'other', 'sub_mechanism': 'crash', 'stage_triggers': [],
                 'role_summary': 'crashed', 'confidence': 'low'},
            ],
        }
        plan = plan_stage_contrastive(pool, stage_profiles, art.read, settings)
        env_group = next(g for g in plan['groups'] if g['stage'] == 'env_prerequisite')
        self.assertEqual(len(env_group['run_ids']), 3)
        self.assertEqual(len(env_group['support_run_ids']), 2)

    def test_stage_group_with_fake_model_profiler_and_checkpoint(self):
        pool, art = _make_pool()
        pool_ref = Resource('batch.json', art.put(canonical_json(pool.to_dict()).encode('utf-8')), 'application/json', 'input')
        calls = []
        calls_charged = []

        async def fake_complete(system, prompt, signal=None, on_response=None):
            calls.append(prompt)
            reply = json.dumps({
                'primary_stage': 'mod_verification',
                'sub_mechanism': 'missing_check',
                'stage_triggers': ['mod_verification'],
                'role_summary': 'observed behavior',
                'confidence': 'high',
            })
            if on_response:
                on_response(SimpleNamespace(text=reply, usage=None))
            return reply

        settings = normalize({'settings': {'method': 'coding_causal_contrastive', 'profile_mode': 'model', 'profile_max_requests': 16}})
        profiler = StageContrastiveProfiler.__new__(StageContrastiveProfiler)
        profiler.config = None
        profiler.artifacts = art
        profiler.instruction = settings['instructions']['profile']
        profiler.settings = settings['settings']
        profiler.identity = {'alias': 'fake-hy4free'}
        profiler.complete = fake_complete
        profiler.sessions = None

        class _Services:
            signal = None
            def check(self): pass
            def observe(self, kind): calls_charged.append(kind)
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def operation(self, coro, stage=None): return await coro

        ports = SimpleNamespace(
            read_batch=lambda r: ResearchBatch.from_dict(json.loads(art.read(r.artifact_id))),
            read=lambda r: json.loads(art.read(r.artifact_id)),
            read_bytes=art.read,
            put_bytes=art.put,
            put=lambda path, obj, kind='diagnostic': Resource(path, art.put(canonical_json(obj).encode('utf-8')), 'application/json', kind),
            group_profiler=profiler,
            create_services=lambda: _Services(),
        )
        spec = SimpleNamespace(parameters={'grouping': settings['settings'], 'profile_instructions': settings['instructions'], 'position': 0})
        result = asyncio.run(group_stage(ports, spec, SimpleNamespace(batches=(pool_ref,), context=())))
        self.assertEqual(result.content_status, 'accepted')
        self.assertEqual(len(calls), len(pool.records))
        self.assertEqual(calls_charged, ['model'] * len(calls))
        cp_ref = next(r for r in result.outputs if r.path == 'checkpoint.json')
        # Second call with checkpoint must make 0 new model calls!
        calls.clear()
        result2 = asyncio.run(group_stage(ports, spec, SimpleNamespace(batches=(pool_ref,), context=(cp_ref,))))
        self.assertEqual(result2.content_status, 'accepted')
        self.assertEqual(len(calls), 0)

    def test_streamlined_registry_and_failure_only_ablation_arm(self):
        # Legacy/redundant grouping methods must be rejected cleanly.
        for obsolete in ('stage_contrastive', 'contrastive', 'version_space', 'identifiability', 'random_execution', 'text_execution', 'matched'):
            with self.assertRaisesRegex(ValueError, 'unknown improvement grouping method'):
                normalize({'settings': {'method': obsolete}})

        for method in ('fixed', 'random', 'text', 'causal_contrastive', 'coding_causal_contrastive'):
            self.assertEqual(normalize({'settings': {'method': method}})['settings']['method'], method)

        # max_anchors=0 yields homogeneous failure-only ablation arm (Arm 4).
        pool, art = _make_pool()
        settings = normalize({'settings': {'method': 'coding_causal_contrastive', 'profile_mode': 'offline', 'max_anchors': 0}})['settings']
        profiles = offline_stage_profiles(pool, art.read, settings)
        plan = plan_stage_contrastive(pool, profiles, art.read, settings)
        self.assertTrue(plan['groups'])
        self.assertEqual(plan['complete_contrast_groups'], 0)
        self.assertTrue(all(not g['support_run_ids'] for g in plan['groups']))
        self.assertTrue(all(g['evidence_purpose'] in {'failure_cohort_no_anchor', 'residual_diagnostic'} for g in plan['groups']))


if __name__ == '__main__':
    unittest.main()
