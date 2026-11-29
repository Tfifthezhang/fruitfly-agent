"""Strategy A: sequential stratum rotation with bandit exploration and failure cooldown."""
from __future__ import annotations

import math
from typing import Any

from ...contracts import CandidateOutcome, ScheduleDecision, ScheduleState, SelectedGroup


def _eligible_groups(plan: dict[str, Any], state: ScheduleState) -> list[tuple[int, dict[str, Any]]]:
    groups = plan.get('groups', [])
    consumed = set(state.consumed_run_ids)
    fresh = [(idx, g) for idx, g in enumerate(groups) if not (set(g.get('run_ids', ())) <= consumed)]
    return fresh if fresh else list(enumerate(groups))


def select(plan: dict[str, Any], state: ScheduleState, settings: dict[str, Any]) -> ScheduleDecision:
    """Select exactly one highest-priority contrastive group for sequential H_t -> H_{t+1} evolution."""
    groups = plan.get('groups', [])
    if not groups:
        raise ValueError('group plan contains no groups to schedule')

    decay_base = float(settings['cooldown_decay'])
    beta = float(settings['exploration_bonus'])
    candidates = _eligible_groups(plan, state)

    scored: list[tuple[float, bool, float, int, dict[str, Any], str]] = []
    stage_best: dict[str, float] = {}
    for pos, group in candidates:
        stage = str(group.get('stage') or 'other')
        base = float(group.get('score', 0.0))
        complete = bool(group.get('template_complete', False))
        consec_fail = state.stage_consecutive_failures.get(stage, 0)
        attempts = state.stage_attempts.get(stage, 0)
        decay = decay_base ** consec_fail
        ucb = beta * math.sqrt(math.log(state.generation + 2.0) / (1.0 + attempts))
        priority = round(base * decay + ucb + (1.0 if complete else 0.0), 6)
        stage_best[stage] = max(stage_best.get(stage, float('-inf')), priority)
        rationale = (
            f'base={base:.3f}, decay={decay:.3f} (consec_fail={consec_fail}), '
            f'ucb={ucb:.3f} (attempts={attempts}), complete={complete}'
        )
        scored.append((priority, complete, base, -pos, group, rationale))

    scored.sort(key=lambda row: (-row[0], not row[1], -row[2], -row[3]))
    best_priority, complete, _, neg_pos, chosen, rationale = scored[0]
    pos = -neg_pos
    selection = SelectedGroup(
        position=pos,
        stage=str(chosen.get('stage') or 'other'),
        score=best_priority,
        template_complete=complete,
        run_ids=tuple(chosen.get('run_ids', ())),
        support_run_ids=tuple(chosen.get('support_run_ids', ())),
        rationale=rationale,
    )
    return ScheduleDecision(
        method='sequential_stratum',
        generation=state.generation,
        selections=(selection,),
        stage_scores={k: round(v, 6) for k, v in sorted(stage_best.items())},
    )


def reconcile(
    decision: ScheduleDecision,
    outcomes: tuple[CandidateOutcome, ...] | list[CandidateOutcome],
    state: ScheduleState,
    settings: dict[str, Any],
) -> tuple[ScheduleState, CandidateOutcome | None]:
    """Commit at most one validated candidate for sequential evolution and update cooldowns."""
    if len(outcomes) > 1:
        raise ValueError('sequential_stratum reconciles at most one candidate per generation')
    attempts = dict(state.stage_attempts)
    accepts = dict(state.stage_acceptances)
    rejects = dict(state.stage_rejections)
    consec = dict(state.stage_consecutive_failures)
    consumed = set(state.consumed_run_ids)

    min_gain = float(settings['min_net_gain'])
    winner: CandidateOutcome | None = None

    if outcomes:
        outcome = outcomes[0]
        attempts[outcome.stage] = attempts.get(outcome.stage, 0) + 1
        if outcome.admissible and outcome.net_gain > min_gain:
            winner = outcome
            accepts[outcome.stage] = accepts.get(outcome.stage, 0) + 1
            consec[outcome.stage] = 0
            consumed.update(outcome.run_ids)
        else:
            rejects[outcome.stage] = rejects.get(outcome.stage, 0) + 1
            consec[outcome.stage] = consec.get(outcome.stage, 0) + 1
    elif decision.selections:
        sel = decision.selections[0]
        attempts[sel.stage] = attempts.get(sel.stage, 0) + 1
        rejects[sel.stage] = rejects.get(sel.stage, 0) + 1
        consec[sel.stage] = consec.get(sel.stage, 0) + 1

    entry = {
        'generation': state.generation,
        'method': 'sequential_stratum',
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
