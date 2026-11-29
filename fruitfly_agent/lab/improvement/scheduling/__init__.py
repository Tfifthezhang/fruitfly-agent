"""Public scheduling dispatch over mutually exclusive Strategy A / B methods."""
from __future__ import annotations

from .contracts import CandidateOutcome, ScheduleDecision, ScheduleState, SelectedGroup
from .methods import parallel_tournament, sequential_stratum
from .registration import normalize


def select_generation_groups(plan: dict, state: ScheduleState, settings: dict) -> ScheduleDecision:
    normalized = normalize({'settings': settings})['settings']
    impl = sequential_stratum if normalized['method'] == 'sequential_stratum' else parallel_tournament
    return impl.select(plan, state, normalized)


def reconcile_generation(
    decision: ScheduleDecision,
    outcomes: tuple[CandidateOutcome, ...] | list[CandidateOutcome],
    state: ScheduleState,
    settings: dict,
) -> tuple[ScheduleState, CandidateOutcome | None]:
    normalized = normalize({'settings': settings})['settings']
    if decision.method != normalized['method']:
        raise ValueError('schedule decision method differs from configured scheduling method')
    impl = sequential_stratum if normalized['method'] == 'sequential_stratum' else parallel_tournament
    return impl.reconcile(decision, outcomes, state, normalized)


__all__ = [
    'CandidateOutcome',
    'ScheduleDecision',
    'ScheduleState',
    'SelectedGroup',
    'reconcile_generation',
    'select_generation_groups',
]
