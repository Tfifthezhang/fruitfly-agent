"""Offline trajectory digest and deterministic 4-stage structural features."""
from __future__ import annotations

from typing import Any

from ....evidence.digest import ENV_RE, WRITE_BASH_RE, compute_trajectory_features, read_or_build_digest
from ....evidence.trajectory import (
    classify_outcome,
    extract_timing_and_artifacts,
    extract_trajectory_events,
    task_display_name,
)

STAGES = (
    'env_prerequisite',
    'mod_verification',
    'delivery_isolation',
    'termination_budget',
)
VALID_STAGES = frozenset((*STAGES, 'other'))


def _offline_stage_classification(
    outcome_type: str,
    features: dict[str, Any],
    instruction: str,
) -> dict[str, Any]:
    """Deterministic 4-stage classification used in offline mode and as fallback."""
    scores = {stage: 0.0 for stage in STAGES}
    triggers: list[str] = []

    if features['env_cmd_count'] > 0:
        triggers.append('env_prerequisite')
        scores['env_prerequisite'] += 1.0 + min(2.0, features['env_error_count'] * 0.7)
        if features['early_error_ratio'] >= 0.4 and features['write_count'] == 0:
            scores['env_prerequisite'] += 2.0

    if features['write_count'] > 0:
        triggers.append('mod_verification')
        scores['mod_verification'] += 1.5
        if not features['has_post_write_check']:
            scores['mod_verification'] += 2.5
        if features['max_consecutive_errors'] >= 3:
            scores['mod_verification'] += 1.5

    if features['isolation_signal_count'] > 0 or features['multi_write_deliverable'] or (
        features['write_count'] >= 2 and features['temp_or_stress_after_write']
    ):
        triggers.append('delivery_isolation')
        scores['delivery_isolation'] += 1.5
        if (features['temp_or_stress_after_write'] and not features['rebuilt_after_stress']) or features['multi_write_deliverable']:
            scores['delivery_isolation'] += 2.8

    elapsed = features.get('elapsed_seconds') or 0.0
    if outcome_type == 'timeout' or features['tool_call_count'] >= 12 or elapsed >= 240:
        triggers.append('termination_budget')
        if outcome_type == 'timeout':
            scores['termination_budget'] += 2.5
            if features['write_count'] == 0 or features['tool_call_count'] >= 15:
                scores['termination_budget'] += 1.0
        elif outcome_type == 'pass' and (features['tool_call_count'] >= 14 or elapsed >= 300):
            scores['termination_budget'] += 2.2
        elif features['tool_call_count'] >= 25:
            scores['termination_budget'] += 1.0

    if features['tool_call_count'] == 0 and outcome_type in {'error', 'timeout'}:
        return {
            'primary_stage': 'other',
            'sub_mechanism': 'no_tool_activity_' + outcome_type,
            'stage_triggers': [],
            'role_summary': f'Execution ended with {outcome_type} before any tool actions.',
            'confidence': 'low',
        }

    if not triggers:
        if ENV_RE.search(instruction[:1200]):
            triggers.append('env_prerequisite')
            scores['env_prerequisite'] += 1.0
        else:
            triggers.append('mod_verification')
            scores['mod_verification'] += 1.0

    primary = max(STAGES, key=lambda s: (scores[s], -STAGES.index(s)))
    if outcome_type == 'pass':
        sub_map = {
            'env_prerequisite': 'staged_env_setup',
            'mod_verification': 'post_edit_verification',
            'delivery_isolation': 'clean_deliverable_isolation',
            'termination_budget': 'bounded_convergence',
        }
        summary = f'Successfully navigated {primary} ({features["tool_call_count"]} tool calls, {features["write_count"]} writes, elapsed={elapsed}s).'
    else:
        if primary == 'env_prerequisite':
            sub = 'dependency_build_failure' if features['env_error_count'] > 0 else 'env_setup_stall'
        elif primary == 'mod_verification':
            sub = 'missing_final_validation' if not features['has_post_write_check'] else 'edit_verify_retry_loop'
        elif primary == 'delivery_isolation':
            sub = 'test_overwrote_deliverable'
        else:
            if outcome_type == 'timeout':
                sub = 'zero_write_exploration_timeout' if features['write_count'] == 0 else 'post_write_debug_loop_timeout'
            else:
                sub = 'budget_exhausted'
        sub_map = {primary: sub}
        summary = f'Ended with {outcome_type} at {primary} ({features["tool_call_count"]} calls, {features["error_count"]} errors, elapsed={elapsed}s).'

    return {
        'primary_stage': primary,
        'sub_mechanism': sub_map[primary],
        'stage_triggers': [s for s in STAGES if s in triggers],
        'role_summary': summary,
        'confidence': 'medium' if scores[primary] >= 2.5 else 'low',
    }


def extract_digest(task, record, read, *, max_characters: int = 6500) -> dict[str, Any]:
    """Build a bounded, deterministic digest and structural feature vector for one execution."""
    return _build_digest(task, record, read, 'unknown', '', max_characters=max_characters)


def extract_digest_for_pool(pool, task, record, read, *, max_characters: int = 6500, include_prompt: bool = True) -> dict[str, Any]:
    """Build a bounded, deterministic digest using the full pool's outcome observations."""
    outcome_type, termination_reason = classify_outcome(pool, record, read)
    return _build_digest(task, record, read, outcome_type, termination_reason,
                         max_characters=max_characters, include_prompt=include_prompt)


def _build_digest(task, record, read, outcome_type: str, termination_reason: str, *,
                  max_characters: int, include_prompt: bool = True) -> dict[str, Any]:
    name = task_display_name(task, record, read)
    events = extract_trajectory_events(record, read)
    timing = extract_timing_and_artifacts(record, read)
    elapsed_s, unfinished, captured_files = timing

    persisted = read_or_build_digest(task, record, read) if outcome_type == 'unknown' else None
    if persisted is not None and persisted.get('features'):
        features = persisted['features']
    else:
        features, _ = compute_trajectory_features(record, read, events=events, timing=timing)

    offline_profile = _offline_stage_classification(outcome_type, features, task.instruction or '')
    digest = {
        'run_id': record.run_id,
        'task_id': record.task_id,
        'task_name': name,
        'outcome_type': outcome_type,
        'termination_reason': termination_reason,
        'features': features,
        'offline_profile': offline_profile,
        'compact_text': '',
    }
    if not include_prompt:
        return digest

    write_indices = [
        i for i, ev in enumerate(events)
        if ev['kind'] == 'toolCall' and (
            (ev['tool'] or '').lower() in {'write', 'edit'}
            or ((ev['tool'] or '').lower() == 'bash' and bool(WRITE_BASH_RE.search(ev['text'])))
        )
    ]

    selected_indices: list[int] = []
    if len(events) <= 18:
        selected_indices = list(range(len(events)))
    else:
        head = list(range(4))
        tail = list(range(len(events) - 7, len(events)))
        anchor_candidates = sorted(set(
            [i for i, ev in enumerate(events) if ev['is_error']]
            + write_indices[-4:]
        ))
        mid_pool = [i for i in anchor_candidates if 4 <= i < len(events) - 7]
        if len(mid_pool) > 6:
            step = len(mid_pool) / 6
            mid = [mid_pool[int(k * step)] for k in range(6)]
        else:
            mid = mid_pool
        selected_indices = sorted(set(head + mid + tail))

    trace_lines = []
    prev = -1
    for i in selected_indices:
        if prev != -1 and i > prev + 1:
            trace_lines.append(f'  ... ({i - prev - 1} events omitted) ...')
        ev = events[i]
        tag = f'{ev["kind"]}' + (f'[{ev["tool"]}]' if ev['tool'] else '') + (' ERR' if ev['is_error'] else '')
        snippet = ' '.join(ev['text'].split())[:200]
        trace_lines.append(f'  #{i} {tag}: {snippet}')
        prev = i

    instr_snippet = ' '.join((task.instruction or '').split())[:850]
    output_snippet = ' '.join((record.output or '').split())[:280]
    cap_summary = ', '.join(f'{f["path"]}({f.get("change")})' for f in captured_files[:6]) or 'none'
    unfinished_summary = ', '.join(f'{u["tool_name"]}:{u["tool_call_id"]}' for u in unfinished[:3]) or 'none'
    header = (
        f'Task: {name} (run_id={record.run_id})\n'
        f'Outcome: {outcome_type} (status={record.status}, termination={termination_reason}, elapsed_seconds={elapsed_s})\n'
        f'Instruction: {instr_snippet}\n'
        f'Structural stats: calls={features["tool_call_count"]}, bash={features["bash_count"]}, '
        f'write_or_redirect={features["write_count"]}, verify_cmds={features["verify_count"]}, '
        f'env_cmds={features["env_cmd_count"]} (env_errs={features["env_error_count"]}), errors={features["error_count"]} '
        f'(max_consec={features["max_consecutive_errors"]}), post_write_check={features["has_post_write_check"]}, '
        f'stress_after_write={features["temp_or_stress_after_write"]}, rebuilt_after_stress={features["rebuilt_after_stress"]}, '
        f'multi_write_paths={features["repeated_write_paths"][:4]}\n'
        f'Captured deliverables: {cap_summary} | Unfinished calls at cutoff: {unfinished_summary}\n'
        f'Key events:\n' + ('\n'.join(trace_lines) if trace_lines else '  (no recorded events)')
    )
    if output_snippet:
        header += f'\nFinal output snippet: {output_snippet}'
    compact_text = header[:max_characters]
    digest['compact_text'] = compact_text
    return digest
