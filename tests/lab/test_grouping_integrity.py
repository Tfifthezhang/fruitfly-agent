"""Exercise the publication and profiling boundaries with synthetic records."""
import asyncio
from dataclasses import replace
import json
import tempfile
from types import SimpleNamespace
import unittest

from fruitfly_agent.improvement.contracts.execution import ExecutionRecord
from fruitfly_agent.improvement.contracts.research import ResearchBatch
from fruitfly_agent.improvement.contracts.tasks import TaskMaterial
from fruitfly_agent.lab.improvement.grouping.factory import create_profiler
from fruitfly_agent.lab.improvement.grouping.methods.causal_contrastive import (
    offline_causal_profiles, plan_causal_contrastive, validate_causal_profiles,
)
from fruitfly_agent.lab.improvement.grouping.publication import compose
from fruitfly_agent.lab.improvement.grouping.registration import normalize
from fruitfly_agent.run.storage.artifacts import DataArtifactStore
from fruitfly_agent.run.storage.research_bundles import ArtifactPort


METHODS = ('causal_contrastive', 'coding_causal_contrastive')
SOURCE = 'sha256:' + '0' * 64


def pool_of(size, *, mixed=False, failures=0):
    tasks = tuple(TaskMaterial(f't{i}', f'Build project number {i}') for i in range(size))
    records = tuple(ExecutionRecord(f'r{i}', task.task_id, task.material_id,
        'sha256:' + str(i % 2 if mixed else 0) * 64, SOURCE, SOURCE, 'completed', '', ())
        for i, task in enumerate(tasks))
    observations = tuple({'run_id': r.run_id, 'semantics': {'scope': 'execution',
        'outcome': 'unmet' if i < failures else 'met'}} for i, r in enumerate(records))
    return ResearchBatch(tasks, records, observations)


class GroupingIntegrityTests(unittest.TestCase):
    def test_residuals_partition_by_actual_identity_before_publication(self):
        pool = pool_of(4, mixed=True)
        for method in METHODS:
            settings = {'method': method, 'profile_mode': 'offline'}
            with self.subTest(method=method):
                found = set()
                for position in (0, 1):
                    batch, receipt = compose(pool, SOURCE, settings, position, None)
                    self.assertEqual({receipt['parent']['harness_id']}, {r.harness_id for r in batch.records})
                    found.update(r.run_id for r in batch.records)
                self.assertEqual({r.run_id for r in pool.records}, found)

    def test_unknown_identity_remains_unknown(self):
        pool = pool_of(2)
        tasks = tuple(replace(t, environment_id='retained-eval-evidence') for t in pool.tasks)
        records = tuple(replace(r, material_id=t.material_id) for r, t in zip(pool.records, tasks))
        for method in METHODS:
            _, decision = compose(ResearchBatch(tasks, records, pool.observations), SOURCE,
                                  {'method': method, 'profile_mode': 'offline'}, 0, None)
            self.assertEqual({'assurance': 'unknown'}, decision['parent'])
            self.assertFalse(decision['quality']['identity_known'])

    def test_no_reuse_even_when_the_only_pass_is_exhausted(self):
        pool = pool_of(5, failures=4)
        settings = normalize({'settings': {'sizing_mode': 'fixed', 'allow_anchor_reuse': False}})['settings']
        profiles = offline_causal_profiles(pool, None, settings)
        for entry in profiles['entries']:
            entry['primary_stage'] = 'rule_alignment_gap'
        plan = plan_causal_contrastive(pool, profiles, None, settings)
        self.assertEqual({'r4': 1}, plan['anchor_reuse_counts'])
        self.assertEqual(1, sum(g['anchor_missing'] for g in plan['groups']))

    def test_profile_cannot_relabel_execution_or_omit_required_fields(self):
        pool = pool_of(2)
        for key, value in [('outcome_type', 'terminal_fail'), ('task_id', 't1'),
                           ('confidence', 'maybe'), ('reward', float('inf')), ('sub_mechanism', None)]:
            with self.subTest(key=key):
                doc = offline_causal_profiles(pool, None, normalize({})['settings'])
                doc['entries'][0][key] = value
                with self.assertRaises(ValueError):
                    validate_causal_profiles(doc, pool)

    def test_supplied_table_bypasses_model_construction_but_checkpoint_does_not(self):
        from fruitfly_agent.lab.improvement.grouping.factory import needs_model_profiling, contrastive_method
        for method in METHODS:
            settings = normalize({'settings': {'method': method, 'profile_mode': 'model'}})['settings']
            policy = contrastive_method(method)
            self.assertFalse(needs_model_profiling(settings, [policy.offline(pool_of(1), None, settings)]))
            self.assertTrue(needs_model_profiling(settings, [{'kind': policy.checkpoint_kind}]))

    def test_supplied_profiles_cannot_change_execution_facts(self):
        from fruitfly_agent.lab.improvement.grouping.factory import contrastive_method
        pool = pool_of(4, failures=2)
        for method in METHODS:
            settings = normalize({'settings': {'method': method, 'profile_mode': 'supplied'}})['settings']
            policy = contrastive_method(method)
            for field, value in [('tool_call_count', 7), ('write_count', 1), ('tool_call_count', False),
                                 ('write_count', None)]:
                with self.subTest(method=method, field=field, value=value):
                    doc = policy.offline(pool, None, settings)
                    features = doc['entries'][0]['features']
                    if value is None:
                        del features[field]
                    else:
                        features[field] = value
                    with self.assertRaisesRegex(ValueError, 'facts'):
                        compose(pool, SOURCE, settings, 0, None, stage_profiles=doc)

    def test_interruption_preserves_completed_labels_and_uncertain_attempts(self):
        pool = pool_of(3)
        for method in METHODS:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as root:
                port = ArtifactPort(DataArtifactStore(root))
                settings = normalize({'settings': {'method': method, 'profile_mode': 'model'}})['settings']
                saved = []
                profiler = create_profiler(None, port, settings=settings, instruction='Classify', identity={},
                                           on_interrupt=saved.append)
                charges = []
                services = SimpleNamespace(check=lambda: None, observe=charges.append, signal=None)

                async def complete(*args, **kwargs):
                    if len(charges) == 2:
                        raise asyncio.CancelledError
                    return '{"primary_stage":"env_prerequisite"}'

                profiler.complete = complete
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(profiler.profile(pool, services))
                reference, = saved
                checkpoint = json.loads(port.read(reference))
                entries = checkpoint['entries']
                self.assertEqual('accepted', entries['r0']['status'])
                self.assertEqual('pending', entries['r1']['status'])
                charges.clear()
                result = asyncio.run(profiler.profile(pool, services, checkpoint=checkpoint))
                self.assertEqual('model_cached', result['entries'][0]['source'])
                self.assertEqual('pending_offline', result['entries'][1]['source'])
                self.assertEqual(len(pool.records) - len(entries), len(charges))

    def test_failure_consumes_the_real_attempt_budget(self):
        for method in METHODS:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as root:
                port = ArtifactPort(DataArtifactStore(root))
                config = normalize({'settings': {'method': method, 'profile_mode': 'model',
                                                  'profile_max_requests': 1}})
                profiler = create_profiler(None, port, settings=config['settings'],
                    identity={'alias': 'fake'}, instruction=config['instructions']['profile'])
                calls, charges = [], []

                async def empty(*args, **kwargs):
                    calls.append(1)
                    return ''

                profiler.complete = empty
                service = SimpleNamespace(check=lambda: None, observe=charges.append, signal=None)
                result = asyncio.run(profiler.profile(pool_of(5), service))
                self.assertEqual(1, len(calls))
                self.assertEqual(['model'], charges)
                self.assertEqual(1, result['producer']['requests'])
                self.assertEqual(5, result['producer']['fallback'])

    def test_resume_requires_permission_and_cannot_restore_outcome_fields(self):
        pool = pool_of(1)
        for method in METHODS:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as root:
                port = ArtifactPort(DataArtifactStore(root))
                settings = normalize({'settings': {'method': method, 'profile_mode': 'model',
                                                    'profile_max_requests': 2}})['settings']
                profiler = create_profiler(None, port, settings=settings, identity={'alias': 'fixture'},
                                           instruction='Classify this record')
                charges = []
                services = SimpleNamespace(check=lambda: None, observe=charges.append, signal=None)

                async def empty(*args, **kwargs):
                    return ''

                async def valid(*args, **kwargs):
                    return '{"primary_stage":"env_prerequisite"}'

                profiler.complete = empty
                failed = asyncio.run(profiler.profile(pool, services))
                self.assertEqual(2 if method == 'coding_causal_contrastive' else 1, len(charges))
                pending = json.loads(port.read(failed['producer']['checkpoint']))
                profiler.complete = valid
                skipped = asyncio.run(profiler.profile(pool, services, checkpoint=pending))
                self.assertEqual(0, skipped['producer']['requests'])
                retried = asyncio.run(profiler.profile(pool, services, checkpoint=pending, retry_pending=True))
                self.assertEqual(1, retried['producer']['requests'])
                accepted = json.loads(port.read(retried['producer']['checkpoint']))
                cached = asyncio.run(profiler.profile(pool, services, checkpoint=accepted))
                self.assertEqual('model_cached', cached['entries'][0]['source'])
                self.assertEqual(0, cached['producer']['requests'])
                accepted['entries']['r0']['result']['outcome_type'] = 'terminal_fail'
                with self.assertRaises(ValueError):
                    asyncio.run(profiler.profile(pool, services, checkpoint=accepted))
                profiler.instruction = 'Changed'
                with self.assertRaises(ValueError):
                    asyncio.run(profiler.profile(pool, services, checkpoint=pending))

    def test_index_preserves_contradictions_and_ignores_ineligible_answers(self):
        from fruitfly_agent.lab.improvement.evidence.observations import ObservationIndex, official_outcome
        pool = pool_of(1)
        record = pool.records[0]
        answer = pool.observations[0]
        opposite = {'run_id': record.run_id, 'semantics': {'outcome': 'unmet'}}
        items = [answer, opposite]
        index = ObservationIndex(iter(items))
        items.clear()
        self.assertEqual((answer, opposite), index.for_run(record.run_id))
        self.assertEqual('unknown', official_outcome(index, record))
        self.assertEqual('met', official_outcome(ObservationIndex([answer, dict(opposite, eligible=False)]), record))

    def test_granted_similarity_penalty_changes_the_frozen_group_score(self):
        from fruitfly_agent.lab.improvement.components.text import TextComponentAdapter
        from fruitfly_agent.lab.improvement.grouping.improvement import GroupingTarget, candidate_group
        from tests.support.configuration import component_parameters, with_component_parameters

        pool = pool_of(3, failures=2)
        baseline = normalize({'settings': {'sizing_mode': 'fixed', 'similarity_weight': 0}})
        profiles = offline_causal_profiles(pool, None, baseline['settings'])
        for row in profiles['entries']:
            row['primary_stage'] = 'rule_alignment_gap'
        target = GroupingTarget(baseline)
        document = TextComponentAdapter(target, target.component_kind).snapshot()
        params = component_parameters(document)
        params['settings']['similarity_weight'] = 8
        changed = with_component_parameters(document, params)
        _, original = compose(pool, SOURCE, baseline['settings'], 0, None, stage_profiles=profiles)
        _, trial = candidate_group(pool, SOURCE, baseline, changed, position=0, stage_profiles=profiles,
                                  options={'editable_fields': ['parameters.settings.similarity_weight']})
        self.assertNotEqual(original['policy_id'], trial['policy_id'])
        self.assertLess(trial['score'], original['score'])
        self.assertEqual(0, baseline['settings']['similarity_weight'])
        with self.assertRaises(ValueError):
            target.validate_options({'editable_fields': ['parameters.settings.batch_size']})

    def test_digest_with_missing_raw_locator_is_rebuilt(self):
        from fruitfly_agent.improvement.contracts.tasks import Resource
        from fruitfly_agent.lab.improvement.evidence.digest import build_execution_digest, read_or_build_digest
        from fruitfly_agent.lab.improvement.evidence import MemoryArtifacts

        pool = pool_of(1)
        store = MemoryArtifacts()
        task = pool.tasks[0]
        events = Resource('evidence/events.json', store.put(b'{"events":[]}'), 'application/json', 'diagnostic')
        record = replace(pool.records[0], artifacts=(events,))
        digest = build_execution_digest(task, record, store.read, observations=pool.observations)
        corrupt = {**digest, 'locators': {}, 'task_name': 'invalid'}
        ref = Resource('evidence/digest.json', store.put(json.dumps(corrupt).encode()), 'application/json', 'diagnostic')
        loaded = read_or_build_digest(task, replace(record, artifacts=(events, ref)), store.read,
                                      observations=pool.observations)
        self.assertEqual(digest, loaded)

    def test_cached_pair_search_matches_exhaustive_selection_after_removals(self):
        from fractions import Fraction
        from itertools import combinations
        from fruitfly_agent.lab.improvement.grouping.methods.coding_causal_contrastive.algorithm import (
            _best_pair, _pair_failure_score,
        )

        rows = [dict(run_id=str(i), task_id=str(i // 2), sub_mechanism=('zero_write', 'post_write')[i % 2],
                     outcome_type=('timeout', 'terminal_fail', 'error')[i % 3]) for i in range(24)]
        cache = {}
        stage = 'termination_budget'
        weight = Fraction(3, 2)

        def similarity(a, b):
            return Fraction((int(a) + int(b)) % 7, 7)

        def tie(run):
            return str((int(run) * 7) % 29)

        def rank(pair):
            a, b = pair
            score, _, sim = _pair_failure_score(a, b, stage, similarity, weight)
            return -score, sim, tie(a['run_id']), tie(b['run_id'])

        while rows:
            pairs = (pair for pair in combinations(rows, 2) if pair[0]['task_id'] != pair[1]['task_id'])
            expected = min(pairs, key=rank, default=None)
            selected = _best_pair(rows, stage, similarity, weight, tie, cache)
            self.assertEqual(expected, selected)
            if selected is None:
                break
            rows = [row for row in rows if row not in selected]
            if rows:
                rows.pop(len(rows) // 2)  # Adaptive sizing can consume an additional partner.

    def test_cancellation_stops_profile_workers_before_another_charge(self):
        with tempfile.TemporaryDirectory() as root:
            port = ArtifactPort(DataArtifactStore(root))
            settings = normalize({'settings': {'method': 'coding_causal_contrastive',
                                               'profile_mode': 'model'}})['settings']
            profiler = create_profiler(None, port, settings=settings, instruction='Classify', identity={})
            charges = []
            signal = asyncio.Event()

            def check():
                if signal.is_set():
                    raise asyncio.CancelledError

            async def interrupt(*args, **kwargs):
                signal.set()
                return '{"primary_stage":"env_prerequisite"}'

            profiler.complete = interrupt
            service = SimpleNamespace(check=check, observe=charges.append, signal=signal)
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(profiler.profile(pool_of(9), service))
            self.assertEqual(['model'], charges)
