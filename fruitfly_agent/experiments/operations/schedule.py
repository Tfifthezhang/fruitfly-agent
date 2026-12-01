"""Generic scheduling orchestration helpers consuming improvement-scheduling."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fruitfly_agent.lab.catalog import builtin_catalog, load_system_config
from fruitfly_agent.lab.improvement.scheduling import (
    CandidateOutcome,
    ScheduleDecision,
    ScheduleState,
    reconcile_generation,
    select_generation_groups,
)
from fruitfly_agent.run.extensions import configured_extensions


def _scheduling_settings(workspace: Path, runtime_config: Path, profile_id: str | None) -> dict[str, Any]:
    extensions = configured_extensions(runtime_config, profile_id=profile_id)
    catalog = extensions.catalog(builtin_catalog()) if extensions.registrations else builtin_catalog()
    profile = load_system_config(runtime_config, catalog=catalog).select(profile_id)
    return dict(profile.component_settings.get('scheduling', {}).get('settings', {'method': 'sequential_stratum'}))


def plan_next_generation(
    workspace: Path,
    runtime_config: Path,
    group_plan_path: Path,
    *,
    state_path: Path | None = None,
    profile_id: str | None = None,
) -> tuple[ScheduleDecision, ScheduleState, dict[str, Any]]:
    """Select the next generation's contrastive group position(s) from a frozen group plan."""
    settings = _scheduling_settings(workspace, runtime_config, profile_id)
    plan = json.loads(group_plan_path.read_text(encoding='utf-8'))
    state = (ScheduleState.from_dict(json.loads(state_path.read_text(encoding='utf-8')))
             if state_path is not None and state_path.is_file() else ScheduleState())
    decision = select_generation_groups(plan, state, settings)
    return decision, state, settings


def advance_schedule_state(
    decision: ScheduleDecision,
    outcomes: list[CandidateOutcome] | tuple[CandidateOutcome, ...],
    state: ScheduleState,
    settings: dict[str, Any],
    *,
    state_path: Path | None = None,
) -> tuple[ScheduleState, CandidateOutcome | None]:
    """Reconcile evaluated candidates and optionally persist updated ScheduleState."""
    next_state, winner = reconcile_generation(decision, outcomes, state, settings)
    if state_path is not None:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(next_state.to_dict(), indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return next_state, winner


def select_group_positions(
    group_plan_path: Path,
    *,
    positions: tuple[int, ...] | list[int] | None = None,
    workspace: Path | None = None,
    runtime_config: Path | None = None,
    state_path: Path | None = None,
    profile_id: str | None = None,
) -> tuple[int, ...]:
    """Resolve explicit group positions or fall back to improvement-scheduling."""
    plan = json.loads(group_plan_path.read_text(encoding='utf-8'))
    total = len(plan.get('groups', ()))
    if positions is not None:
        resolved = tuple(dict.fromkeys(int(p) for p in positions))
        if not resolved or any(p < 0 or p >= total for p in resolved):
            raise ValueError('group positions must refer to valid entries in group-plan.json')
        return resolved
    if workspace is None or runtime_config is None:
        return tuple(range(min(3, total)))
    decision, _, _ = plan_next_generation(
        workspace, runtime_config, group_plan_path, state_path=state_path, profile_id=profile_id,
    )
    return tuple(s.position for s in decision.selections)


async def run_multi_group_proposals(
    positions: tuple[int, ...] | list[int],
    *,
    pool_artifact: str,
    alias_prefix: str,
    run_stage,
) -> list[dict[str, Any]]:
    """Run group -> organize -> propose for each selected position with isolated aliases."""
    results: list[dict[str, Any]] = []
    for pos in tuple(dict.fromkeys(int(p) for p in positions)):
        group_alias = f'{alias_prefix}-g{pos}-group'
        evidence_alias = f'{alias_prefix}-g{pos}-evidence'
        candidate_alias = f'{alias_prefix}-g{pos}-candidate'
        group_res = await run_stage(
            'group',
            inputs={'batches': [pool_artifact]},
            position=pos,
            publish_as=group_alias,
        )
        org_res = await run_stage(
            'organize',
            inputs={'batches': [group_alias]},
            publish_as=evidence_alias,
        )
        prop_res = await run_stage(
            'propose',
            inputs={'batches': [group_alias], 'evidence': [evidence_alias]},
            publish_as=candidate_alias,
        )
        results.append({
            'position': pos,
            'group_alias': group_alias,
            'evidence_alias': evidence_alias,
            'candidate_alias': candidate_alias,
            'group': group_res,
            'organize': org_res,
            'propose': prop_res,
        })
    return results
