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
