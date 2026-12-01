"""Domain-agnostic causal mechanism and continuous-reward stratification features."""
from __future__ import annotations

from typing import Any

from ....evidence.digest import build_execution_digest, compute_trajectory_features
from ....evidence.trajectory import classify_outcome, extract_trajectory_events, task_display_name

CAUSAL_CLUSTERS = (
    'termination_budget',
    'delivery_contamination',
    'tool_friction',
    'context_pressure',
    'verification_gap',
    'rule_alignment_gap',
)


def extract_record_reward(pool, record) -> float | None:
    """Return numeric execution reward from pool observations when available."""
    for obs in getattr(pool, 'observations', ()):
        if not isinstance(obs, dict) or obs.get('run_id') != record.run_id:
            continue
        sem = obs.get('semantics')
        if isinstance(sem, dict) and sem.get('scope', 'execution') != 'execution':
            continue
        val = obs.get('value')
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return round(float(val), 6)
        raw = obs.get('raw_value')
        if isinstance(raw, dict):
            r = raw.get('reward') if raw.get('reward') is not None else raw.get('overall')
            if isinstance(r, (int, float)) and not isinstance(r, bool):
                return round(float(r), 6)
    return None


def reward_stratum(outcome_type: str, reward: float | None, *, near_miss_threshold: float = 0.7) -> str:
    """Stratify executions across binary and continuous reward benchmarks."""
    if outcome_type == 'pass':
        return 'pass'
    if outcome_type in {'timeout', 'error'}:
        return 'hard_error_timeout'
    if reward is None:
        return 'binary_fail'
    if reward >= near_miss_threshold:
        return 'near_miss_fail'
    return 'low_score_fail'


def classify_causal_mechanism(
    outcome_type: str,
    features: dict[str, Any],
    harness_signals: dict[str, dict[str, Any]],
    reward: float | None,
    stratum: str,
) -> dict[str, Any]:
    """Derive domain-agnostic Harness mechanism cluster from 5-dimension signals."""
    calls = features.get('tool_call_count', 0)
    writes = features.get('write_count', 0)
    verifies = features.get('verify_count', 0)
    errors = features.get('error_count', 0)
    max_consec = features.get('max_consecutive_errors', 0)
    env_errors = features.get('env_error_count', 0)
    elapsed = features.get('elapsed_seconds')
    compactions = harness_signals.get('context_pressure', {}).get('compaction_count', 0)

    if calls == 0 and outcome_type != 'pass':
        return {
            'primary_stage': 'other',
            'sub_mechanism': 'zero_tool_activity',
            'stage_triggers': ['other'],
            'role_summary': f'Ended with {outcome_type} before any tool calls.',
            'confidence': 'low',
        }

    if outcome_type == 'pass':
        triggers = []
        if compactions > 0:
            triggers.append('context_pressure')
        if features.get('has_post_write_check'):
            triggers.append('verification_gap')
        if errors > 0:
            triggers.append('tool_friction')
        if not triggers:
            triggers = ['verification_gap'] if writes > 0 else ['rule_alignment_gap']
        primary = triggers[0]
        sub = 'post_edit_verification' if features.get('has_post_write_check') else 'bounded_convergence'
        return {
            'primary_stage': primary,
            'sub_mechanism': sub,
            'stage_triggers': triggers,
            'role_summary': f'Passed ({calls} calls, {writes} writes, elapsed={elapsed}s).',
            'confidence': 'medium',
        }

    scores: dict[str, int] = {c: 0 for c in CAUSAL_CLUSTERS}
    triggers: list[str] = []

    if outcome_type == 'timeout' or features.get('unfinished_calls', 0) > 0:
        scores['termination_budget'] += 6
        triggers.append('termination_budget')
    elif elapsed is not None and elapsed >= 360 and writes == 0:
        scores['termination_budget'] += 4
        triggers.append('termination_budget')

    if features.get('temp_or_stress_after_write') and not features.get('rebuilt_after_stress'):
        scores['delivery_contamination'] += 5
        triggers.append('delivery_contamination')

    if compactions > 0 or features.get('total_events', 0) >= 60:
        scores['context_pressure'] += 4 if compactions > 0 else 2
        triggers.append('context_pressure')

    if env_errors > 0 or max_consec >= 2 or errors >= 3:
        scores['tool_friction'] += 4 if (env_errors > 0 or max_consec >= 2) else 3
        triggers.append('tool_friction')

    if writes > 0 and not features.get('has_post_write_check'):
        scores['verification_gap'] += 3
        triggers.append('verification_gap')

    if writes > 0 and features.get('has_post_write_check'):
        scores['rule_alignment_gap'] += 4
        triggers.append('rule_alignment_gap')
    elif writes == 0 and outcome_type == 'terminal_fail' and errors == 0:
        scores['rule_alignment_gap'] += 3
        triggers.append('rule_alignment_gap')

    best = max(CAUSAL_CLUSTERS, key=lambda k: (scores[k], k == 'rule_alignment_gap'))
    if scores[best] == 0:
        best = 'rule_alignment_gap'
        triggers = ['rule_alignment_gap']

    sub_map = {
        'termination_budget': 'zero_write_timeout' if writes == 0 else 'long_horizon_timeout',
        'delivery_contamination': 'stress_overwrote_deliverable',
        'tool_friction': 'env_or_tool_error_loop' if max_consec >= 2 else 'tool_errors',
        'context_pressure': 'post_compaction_drift' if compactions > 0 else 'high_turn_drift',
        'verification_gap': 'missing_post_write_check',
        'rule_alignment_gap': 'verified_but_rule_mismatch' if features.get('has_post_write_check') else 'output_contract_mismatch',
    }
    reward_note = f', reward={reward:.3f}' if reward is not None else ''
    return {
        'primary_stage': best,
        'sub_mechanism': sub_map.get(best, best),
        'stage_triggers': sorted(set(triggers)),
        'role_summary': f'Ended with {outcome_type} ({stratum}{reward_note}) at {best} ({calls} calls, {errors} errors).',
        'confidence': 'medium',
    }


def extract_causal_digest(pool, task, record, read, *, near_miss_threshold: float = 0.7) -> dict[str, Any]:
    """Build enriched execution digest with continuous reward stratum and causal cluster."""
    base = build_execution_digest(task, record, read, observations=getattr(pool, 'observations', ()))
    events = extract_trajectory_events(record, read)
    flat_features, harness_signals = compute_trajectory_features(record, read, events=events)
    reward = extract_record_reward(pool, record)
    outcome_type = base['outcome']['outcome_type']
    stratum = reward_stratum(outcome_type, reward, near_miss_threshold=near_miss_threshold)
    causal = classify_causal_mechanism(outcome_type, flat_features, harness_signals, reward, stratum)
    return {
        **base,
        'task_name': task_display_name(task, record, read),
        'reward': reward,
        'reward_stratum': stratum,
        'causal': causal,
    }
