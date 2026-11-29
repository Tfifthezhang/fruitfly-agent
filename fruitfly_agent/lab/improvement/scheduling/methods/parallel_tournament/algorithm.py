"""Strategy B: parallel multi-stage tournament with single-winner reconciliation."""
from __future__ import annotations

from typing import Any

from ...contracts import CandidateOutcome, ScheduleDecision, ScheduleState, SelectedGroup


def _eligible_groups(plan: dict[str, Any], state: ScheduleState) -> list[tuple[int, dict[str, Any]]]:
    groups = plan.get('groups', [])
    consumed = set(state.consumed_run_ids)
    fresh = [(idx, g) for idx, g in enumerate(groups) if not (set(g.get('run_ids', ())) <= consumed)]
    return fresh if fresh else list(enumerate(groups))


def select(plan: dict[str, Any], state: ScheduleState, settings: dict[str, Any]) -> ScheduleDecision:
    """Select at most one highest-priority group per distinct mechanism stage, up to max_parallel_groups."""
    groups = plan.get('groups', [])
    if not groups:
        raise ValueError('group plan contains no groups to schedule')

    max_k = int(settings['max_parallel_groups'])
    decay_base = float(settings['cooldown_decay'])
    candidates = _eligible_groups(plan, state)

    best_per_stage: dict[str, tuple[float, bool, float, int, dict[str, Any], str]] = {}
    for pos, group in candidates:
        stage = str(group.get('stage') or 'other')
        base = float(group.get('score', 0.0))
        complete = bool(group.get('template_complete', False))
        consec_fail = state.stage_consecutive_failures.get(stage, 0)
        decay = decay_base ** consec_fail
        priority = round(base * decay + (1.0 if complete else 0.0), 6)
        rationale = f'tournament_stage={stage}, base={base:.3f}, decay={decay:.3f}, complete={complete}'
        row = (priority, complete, base, -pos, group, rationale)
        prev = best_per_stage.get(stage)
        if prev is None or (row[0], row[1], row[2], row[3]) > (prev[0], prev[1], prev[2], prev[3]):
            best_per_stage[stage] = row

    ranked = sorted(best_per_stage.values(), key=lambda row: (-row[0], not row[1], -row[2], -row[3]))[:max_k]
    selections = tuple(
        SelectedGroup(
            position=-row[3],
            stage=str(row[4].get('stage') or 'other'),
            score=row[0],
            template_complete=row[1],
            run_ids=tuple(row[4].get('run_ids', ())),
            support_run_ids=tuple(row[4].get('support_run_ids', ())),
            rationale=row[5],
        )
        for row in ranked
    )
    return ScheduleDecision(
        method='parallel_tournament',
        generation=state.generation,
        selections=selections,
        stage_scores={stage: row[0] for stage, row in sorted(best_per_stage.items())},
    )


def reconcile(
    decision: ScheduleDecision,
    outcomes: tuple[CandidateOutcome, ...] | list[CandidateOutcome],
    state: ScheduleState,
    settings: dict[str, Any],
) -> tuple[ScheduleState, CandidateOutcome | None]:
    """Select at most ONE winning candidate (highest net_gain > min_net_gain) to avoid policy interference."""
    attempts = dict(state.stage_attempts)
    accepts = dict(state.stage_acceptances)
    rejects = dict(state.stage_rejections)
    consec = dict(state.stage_consecutive_failures)
    consumed = set(state.consumed_run_ids)

    min_gain = float(settings['min_net_gain'])
    for outcome in outcomes:
        attempts[outcome.stage] = attempts.get(outcome.stage, 0) + 1

    eligible = [o for o in outcomes if o.admissible and o.net_gain > min_gain]
    winner: CandidateOutcome | None = None
    if eligible:
        eligible.sort(key=lambda o: (-o.net_gain, o.regressions, o.position))
        winner = eligible[0]
        accepts[winner.stage] = accepts.get(winner.stage, 0) + 1
        consec[winner.stage] = 0
        consumed.update(winner.run_ids)

    for outcome in outcomes:
        if winner is not None and outcome.position == winner.position and outcome.candidate_id == winner.candidate_id:
            continue
        rejects[outcome.stage] = rejects.get(outcome.stage, 0) + 1
        consec[outcome.stage] = consec.get(outcome.stage, 0) + 1

    entry = {
        'generation': state.generation,
        'method': 'parallel_tournament',
        'selected_positions': [s.position for s in decision.selections],
        'winner_candidate_id': winner.candidate_id if winner else None,
        'winner_stage': winner.stage if winner else None,
        'winner_net_gain': winner.net_gain if winner else 0.0,
    }
    next_state = ScheduleState(
        generation=state.generation + 1,
        stage_attempts=attempts,
        stage_acceptances=accepts,
        stage_rejections=rejects,
        stage_consecutive_failures=consec,
        consumed_run_ids=tuple(sorted(consumed)),
        history=(*state.history, entry),
    )
    return next_state, winner
