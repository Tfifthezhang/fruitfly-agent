"""Offline tests for mutually exclusive multi-group optimization schedulers (Strategy A / B)."""
import json
from pathlib import Path
import tempfile
import unittest

from fruitfly_agent.experiments.operations.schedule import advance_schedule_state, plan_next_generation
from fruitfly_agent.lab.catalog import builtin_catalog, load_system_config, optimization_grants
from fruitfly_agent.lab.improvement.components.text import TextComponentAdapter
from fruitfly_agent.lab.improvement.scheduling import (
    CandidateOutcome,
    ScheduleState,
    reconcile_generation,
    select_generation_groups,
)
from fruitfly_agent.lab.improvement.scheduling.improvement import SchedulingTarget, candidate_schedule
from fruitfly_agent.lab.improvement.scheduling.registration import normalize
from tests.support.configuration import component_parameters, with_component_parameters


def _sample_plan():
    return {
        'kind': 'trajectory-group-plan',
        'method': 'coding_causal_contrastive',
        'groups': [
            {'stage': 'env_prerequisite', 'score': 6.0, 'template_complete': True,
             'run_ids': ['r1', 'r2'], 'support_run_ids': ['s1']},
            {'stage': 'env_prerequisite', 'score': 5.5, 'template_complete': True,
             'run_ids': ['r3', 'r4'], 'support_run_ids': ['s1']},
            {'stage': 'mod_verification', 'score': 5.8, 'template_complete': True,
             'run_ids': ['r5', 'r6'], 'support_run_ids': ['s2']},
            {'stage': 'termination_budget', 'score': 5.4, 'template_complete': True,
             'run_ids': ['r7', 'r8'], 'support_run_ids': ['s3']},
            {'stage': 'delivery_isolation', 'score': 4.9, 'template_complete': True,
             'run_ids': ['r9', 'r10'], 'support_run_ids': ['s4']},
        ],
    }


class GroupSchedulingTests(unittest.TestCase):
    def test_mutually_exclusive_normalization_and_catalog_registration(self):
        seq = normalize({'settings': {'method': 'sequential_stratum'}})
        self.assertEqual(seq['settings']['method'], 'sequential_stratum')
        tour = normalize({'settings': {'method': 'parallel_tournament', 'max_parallel_groups': 4}})
        self.assertEqual(tour['settings']['method'], 'parallel_tournament')
        self.assertEqual(tour['settings']['max_parallel_groups'], 4)
        with self.assertRaises(ValueError):
            normalize({'settings': {'method': 'sequential_stratum', 'max_parallel_groups': 3}})
        with self.assertRaises(ValueError):
            normalize({'settings': {'method': 'parallel_tournament', 'exploration_bonus': 1.0}})

        catalog = builtin_catalog()
        surface = catalog.get('component-improvement').configuration_surfaces
        self.assertIn('improvement-scheduling', {s.id for s in surface})

    def test_strategy_a_sequential_stratum_cooldown_and_rotation(self):
        plan = _sample_plan()
        settings = {'method': 'sequential_stratum', 'cooldown_decay': 0.5, 'exploration_bonus': 2.0, 'min_net_gain': 0.0}
        state = ScheduleState()

        # Generation 0 picks highest scoring group (position 0: env_prerequisite).
        d0 = select_generation_groups(plan, state, settings)
        self.assertEqual(len(d0.selections), 1)
        self.assertEqual(d0.selections[0].position, 0)
        self.assertEqual(d0.selections[0].stage, 'env_prerequisite')

        # Simulate rejection on env_prerequisite -> consecutive_failures=1 decays env_prerequisite priority.
        state, winner = reconcile_generation(
            d0,
            [CandidateOutcome(position=0, stage='env_prerequisite', candidate_id='cand-0',
                              fixes=0, regressions=1, net_gain=-1.0, admissible=False, run_ids=('r1', 'r2'))],
            state,
            settings,
        )
        self.assertIsNone(winner)
        self.assertEqual(state.stage_consecutive_failures['env_prerequisite'], 1)

        # Generation 1 must rotate away from decayed env_prerequisite to mod_verification (pos 2).
        d1 = select_generation_groups(plan, state, settings)
        self.assertEqual(d1.selections[0].stage, 'mod_verification')

        # Accept mod_verification -> consumes r5, r6 and advances generation.
        state, winner = reconcile_generation(
            d1,
            [CandidateOutcome(position=d1.selections[0].position, stage='mod_verification', candidate_id='cand-1',
                              fixes=4, regressions=0, net_gain=4.0, admissible=True, run_ids=('r5', 'r6'))],
            state,
            settings,
        )
        self.assertIsNotNone(winner)
        self.assertEqual(winner.candidate_id, 'cand-1')
        self.assertEqual(set(state.consumed_run_ids), {'r5', 'r6'})

        # Generation 2 must explore unvisited termination_budget or delivery_isolation instead of starved loop.
        d2 = select_generation_groups(plan, state, settings)
        self.assertIn(d2.selections[0].stage, {'termination_budget', 'delivery_isolation'})

    def test_strategy_b_parallel_tournament_selects_distinct_stages_and_single_winner(self):
        plan = _sample_plan()
        settings = {'method': 'parallel_tournament', 'max_parallel_groups': 3, 'cooldown_decay': 0.5, 'min_net_gain': 0.0}
        state = ScheduleState()

        d0 = select_generation_groups(plan, state, settings)
        self.assertEqual(len(d0.selections), 3)
        stages = [s.stage for s in d0.selections]
        # Distinct stages prevent multi-patch collision inside the same mechanism stratum.
        self.assertEqual(len(stages), len(set(stages)))
        self.assertEqual(set(stages), {'env_prerequisite', 'mod_verification', 'termination_budget'})

        # Two admissible candidates + one regression: reconciler picks ONLY ONE winner (highest net_gain).
        outcomes = [
            CandidateOutcome(position=0, stage='env_prerequisite', candidate_id='c-env',
                             fixes=3, regressions=0, net_gain=3.0, admissible=True, run_ids=('r1', 'r2')),
            CandidateOutcome(position=2, stage='mod_verification', candidate_id='c-mod',
                             fixes=5, regressions=0, net_gain=5.0, admissible=True, run_ids=('r5', 'r6')),
            CandidateOutcome(position=3, stage='termination_budget', candidate_id='c-to',
                             fixes=2, regressions=3, net_gain=-1.0, admissible=False, run_ids=('r7', 'r8')),
        ]
        next_state, winner = reconcile_generation(d0, outcomes, state, settings)
        self.assertIsNotNone(winner)
        self.assertEqual(winner.candidate_id, 'c-mod')
        self.assertEqual(next_state.stage_acceptances.get('mod_verification'), 1)
        self.assertEqual(set(next_state.consumed_run_ids), {'r5', 'r6'})
        self.assertEqual(next_state.stage_consecutive_failures.get('termination_budget'), 1)

    def test_improvement_target_and_experiments_operations_helper(self):
        plan = _sample_plan()
        state = ScheduleState(generation=1, stage_attempts={'env_prerequisite': 1})
        baseline = normalize({'settings': {'method': 'sequential_stratum', 'exploration_bonus': 0.0}})
        target = SchedulingTarget(baseline)
        adapter = TextComponentAdapter(target, target.component_kind)
        doc = adapter.snapshot()
        params = component_parameters(doc)
        params['settings']['exploration_bonus'] = 5.0
        changed = with_component_parameters(doc, params)

        d_base = candidate_schedule(plan, state, baseline, doc, options={'editable_fields': ['parameters.settings.exploration_bonus']})
        d_cand = candidate_schedule(plan, state, baseline, changed, options={'editable_fields': ['parameters.settings.exploration_bonus']})
        self.assertNotEqual(d_base.stage_scores, d_cand.stage_scores)

        # Protected field edit must fail.
        params_bad = component_parameters(doc)
        params_bad['settings']['cooldown_decay'] = 0.9
        with self.assertRaises(ValueError):
            target.validate_change(adapter.to_text(with_component_parameters(doc, params_bad)),
                                   {'editable_fields': ['parameters.settings.exploration_bonus']})

        # Round-trip via runtime config & experiments.operations.schedule
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / 'runtime.yaml'
            runtime.write_text(
                'models: {file: m.yaml}\ndefault_profile: p\nprofiles:\n  p:\n    models:\n      roles:\n        executor: fake\n'
                '    I:\n      improvement-scheduling:\n        inline:\n          id: improvement-scheduling\n'
                '          role: I\n          implementation: improvement-scheduling\n'
                '          parameters:\n            settings:\n              method: parallel_tournament\n              max_parallel_groups: 2\n',
                encoding='utf-8',
            )
            (root / 'm.yaml').write_text('models:\n  fake:\n    provider: openai\n    model: fake\n', encoding='utf-8')
            plan_path = root / 'group-plan.json'
            plan_path.write_text(json.dumps(plan), encoding='utf-8')
            state_path = root / 'schedule-state.json'

            catalog = builtin_catalog()
            profile = load_system_config(runtime, catalog=catalog).select('p')
            grants = optimization_grants(profile, catalog, selection='all_admitted')
            self.assertEqual(grants['improvement-scheduling']['editable_fields'], ['parameters.settings.max_parallel_groups'])

            dec, cur_state, cfg = plan_next_generation(root, runtime, plan_path, state_path=state_path, profile_id='p')
            self.assertEqual(dec.method, 'parallel_tournament')
            self.assertEqual(len(dec.selections), 2)
            nxt, win = advance_schedule_state(
                dec,
                [CandidateOutcome(s.position, s.stage, f'cand-{s.position}', 2, 0, 2.0, True, s.run_ids)
                 for s in dec.selections],
                cur_state,
                cfg,
                state_path=state_path,
            )
            self.assertIsNotNone(win)
            self.assertTrue(state_path.is_file())
            self.assertEqual(nxt.generation, 1)


if __name__ == '__main__':
    unittest.main()
