"""Deterministic 5-dimension execution digest and import-stage pool health checks."""
from __future__ import annotations

from collections import Counter
import json
import re
from typing import Any
from types import SimpleNamespace

from .observations import ObservationIndex
from .trajectory import (
    classify_outcome,
    extract_timing_and_artifacts,
    extract_trajectory_events,
    read_json_artifact,
    task_display_name,
)

DIGEST_PATH = 'evidence/digest.json'

ENV_RE = re.compile(
    r'\b(apt-get|apt|pip|pip3|conda|mamba|cargo|rustc|gcc|g\+\+|clang|make|cmake|'
    r'meson|ninja|configure|npm|yarn|brew|yum|apk|dpkg|install|build|compile|'
    r'cython|wheel|setuptools|rscript|opam|dune|qemu|docker|service|systemctl)\b',
    re.IGNORECASE,
)
WRITE_BASH_RE = re.compile(
    r'(?:(?<!\d)>{1,2}\s*(?!/dev/null)\S+|\bsed\s+-i\b|\btee\s+|\bcp\s+|\bmv\s+|\bcat\s*>\s*|'
    r'\bopen\([^)]*,\s*(?:mode\s*=\s*)?[\'"][^\'"]*[wax+][^\'"]*[\'"]|'
    r'\.(?:write_text|write_bytes|to_excel|to_csv|to_parquet|to_json|save)\()',
    re.IGNORECASE,
)
VERIFY_RE = re.compile(
    r'\b(pytest|unittest|test|tests|check|verify|assert|diff|cmp|curl|wget|'
    r'md5sum|sha256sum|jq|python3?|node|cargo\s+test|make\s+test|make\s+check|rscript)\b',
    re.IGNORECASE,
)
ISOLATION_RE = re.compile(
    r'\b(stress|edge|temp|tmp|backup|restore|overwrite|clean|cleanup|sample|dummy|mock|fixture)\b',
    re.IGNORECASE,
)
BASH_REDIRECT_TARGET_RE = re.compile(r'(?<!\d)>{1,2}\s*(/[^\s;|&\'"]+)')


def compute_trajectory_features(
    record,
    read,
    *,
    events: list[dict[str, Any]] | None = None,
    timing=None,
    facts: Any = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Compute flat structural features and 5-dimension Harness component signals.

    Returns (flat_features, harness_signals). Zero model requests.
    """
    if events is None:
        events = extract_trajectory_events(record, read)
    elapsed_s, unfinished, captured_files = (extract_timing_and_artifacts(record, read)
                                             if timing is None else timing)

    calls = [e for e in events if e['kind'] == 'toolCall']
    results = [e for e in events if e['kind'] == 'toolResult']

    write_indices: list[int] = []
    verify_indices: list[int] = []
    stress_indices: list[int] = []
    write_path_counts: Counter[str] = Counter()
    errors_by_tool: Counter[str] = Counter()
    env_cmd_count = 0
    env_error_count = 0
    bash_count = 0
    write_edit_count = 0
    read_count = 0
    subagent_calls = 0
    subagent_errors = 0
    explicit_timeouts: list[str] = []

    for i, ev in enumerate(events):
        if ev['kind'] != 'toolCall':
            continue
        tool = (ev['tool'] or '').lower()
        txt = ev['text']
        if tool == 'bash':
            bash_count += 1
            m_to = re.search(r'timeout=(\d+)', txt)
            if m_to:
                explicit_timeouts.append(m_to.group(1))
        elif tool in {'write', 'edit'}:
            write_edit_count += 1
        elif tool == 'read':
            read_count += 1
        elif 'subagent' in tool or 'delegate' in tool:
            subagent_calls += 1

        is_write = tool in {'write', 'edit'} or (tool == 'bash' and bool(WRITE_BASH_RE.search(txt)))
        is_env = tool == 'bash' and bool(ENV_RE.search(txt))
        is_verify = tool == 'bash' and bool(VERIFY_RE.search(txt))
        is_iso = bool(ISOLATION_RE.search(txt))

        if is_write:
            write_indices.append(i)
            if ev.get('path'):
                write_path_counts[ev['path']] += 1
            else:
                for target in BASH_REDIRECT_TARGET_RE.findall(txt):
                    if not target.startswith('/tmp/') and not target.startswith('/dev/'):
                        write_path_counts[target] += 1
        next_res = next((e for e in events[i + 1:i + 4] if e['kind'] == 'toolResult'), None)
        if is_env:
            env_cmd_count += 1
            if next_res and next_res['is_error']:
                env_error_count += 1
        if ('subagent' in tool or 'delegate' in tool) and next_res and next_res['is_error']:
            subagent_errors += 1
        if is_verify:
            verify_indices.append(i)
        if is_iso:
            stress_indices.append(i)

    error_count = 0
    max_consec_err = 0
    cur_err = 0
    call_tool_by_id = {
        c['call_id']: c['tool']
        for c in calls
        if c.get('call_id') and c.get('tool')
    }
    for r in results:
        if r['is_error']:
            error_count += 1
            cur_err += 1
            max_consec_err = max(max_consec_err, cur_err)
            tool_name = r.get('tool') or call_tool_by_id.get(r.get('call_id')) or 'unknown'
            errors_by_tool[str(tool_name).lower()] += 1
        else:
            cur_err = 0

    first_third = results[:max(1, len(results) // 3)] if results else []
    early_error_ratio = round(sum(1 for r in first_third if r['is_error']) / max(1, len(first_third)), 3) if first_third else 0.0
    last_write = write_indices[-1] if write_indices else -1
    has_post_write_check = bool(write_indices and any(v > last_write for v in verify_indices))
    first_write = write_indices[0] if write_indices else -1
    temp_or_stress_after_write = bool(write_indices and any(s > first_write for s in stress_indices))
    last_stress = stress_indices[-1] if stress_indices else -1
    rebuilt_after_stress = bool(temp_or_stress_after_write and last_write > last_stress)
    repeated_paths = sorted(p for p, c in write_path_counts.items() if c >= 2)
    multi_write_deliverable = any(not p.startswith('/tmp/') for p in repeated_paths)
    captured_changes = sum(1 for f in captured_files if f.get('change') in {'created', 'modified'})
    has_final_answer = any(e['kind'] == 'assistant' for e in events[-3:]) if events else False

    reading_scope = read_json_artifact(record, 'diagnostics/reading-scope.json', read) or {}
    raw_extensions = reading_scope.get('extensions')
    extensions = raw_extensions if isinstance(raw_extensions, dict) else {}
    raw_comp = extensions.get('compaction', 0)
    compaction_count = int(raw_comp.get('observed_count', 0) if isinstance(raw_comp, dict) else (raw_comp or 0))

    input_tokens = 0
    output_tokens = 0
    usage_rows = getattr(facts, 'usage', None)
    if usage_rows is None:
        facts_doc = (read_json_artifact(record, 'execution-facts.json', read)
                     or read_json_artifact(record, 'diagnostics/execution-facts.json', read)
                     or {})
        usage_rows = facts_doc.get('usage')
    if isinstance(usage_rows, (list, tuple)):
        for row in usage_rows:
            if hasattr(row, 'input_tokens'):
                input_tokens += int(getattr(row, 'input_tokens', 0) or 0)
                output_tokens += int(getattr(row, 'output_tokens', 0) or 0)
            elif isinstance(row, dict):
                input_tokens += int(row.get('input_tokens', 0) or 0)
                output_tokens += int(row.get('output_tokens', 0) or 0)

    flat_features: dict[str, Any] = {
        'total_events': len(events),
        'tool_call_count': len(calls),
        'bash_count': bash_count,
        'write_edit_count': write_edit_count,
        'read_count': read_count,
        'write_count': len(write_indices),
        'verify_count': len(verify_indices),
        'env_cmd_count': env_cmd_count,
        'env_error_count': env_error_count,
        'error_count': error_count,
        'max_consecutive_errors': max_consec_err,
        'early_error_ratio': early_error_ratio,
        'has_post_write_check': has_post_write_check,
        'isolation_signal_count': len(stress_indices),
        'temp_or_stress_after_write': temp_or_stress_after_write,
        'rebuilt_after_stress': rebuilt_after_stress,
        'multi_write_deliverable': multi_write_deliverable,
        'repeated_write_paths': repeated_paths,
        'elapsed_seconds': elapsed_s,
        'unfinished_calls': len(unfinished),
        'explicit_timeouts': explicit_timeouts[:8],
        'captured_deliverable_changes': captured_changes,
        'has_final_answer': has_final_answer,
    }

    error_rate = round(error_count / len(calls), 3) if calls else 0.0
    harness_signals: dict[str, dict[str, Any]] = {
        'prompt_discipline': {
            'bash_count': bash_count,
            'write_edit_count': write_edit_count,
            'read_count': read_count,
            'write_count': len(write_indices),
            'verify_count': len(verify_indices),
            'has_post_write_check': has_post_write_check,
            'isolation_signal_count': len(stress_indices),
            'temp_or_stress_after_write': temp_or_stress_after_write,
            'rebuilt_after_stress': rebuilt_after_stress,
            'multi_write_deliverable': multi_write_deliverable,
            'repeated_write_paths': repeated_paths[:6],
            'captured_deliverable_changes': captured_changes,
            'has_final_answer': has_final_answer,
        },
        'tool_friction': {
            'tool_call_count': len(calls),
            'error_count': error_count,
            'error_rate': error_rate,
            'max_consecutive_errors': max_consec_err,
            'early_error_ratio': early_error_ratio,
            'env_cmd_count': env_cmd_count,
            'env_error_count': env_error_count,
            'errors_by_tool': dict(errors_by_tool.most_common(5)),
        },
        'context_pressure': {
            'total_events': len(events),
            'model_calls': int(getattr(record, 'model_calls', 0) or 0),
            'compaction_count': compaction_count,
            'input_tokens': input_tokens,
            'output_tokens': output_tokens,
        },
        'delegation_signals': {
            'subagent_calls': subagent_calls,
            'subagent_errors': subagent_errors,
        },
        'termination_budget': {
            'elapsed_seconds': elapsed_s,
            'unfinished_calls': len(unfinished),
            'explicit_timeouts': explicit_timeouts[:8],
        },
    }
    return flat_features, harness_signals


def _locators(record):
    return {
        r.path: r.artifact_id
        for r in record.artifacts
        if r.kind == 'trajectory'
        or r.path in {
            'evidence/events.json',
            'diagnostics/outcome.json',
            'diagnostics/capture-manifest.json',
            'diagnostics/execution-facts.json',
            'agent/0/operations.json',
        }
    }


def build_execution_digest(
    task,
    record,
    read,
    *,
    observations: tuple[dict[str, Any], ...] = (),
    facts: Any = None,
) -> dict[str, Any]:
    """Build deterministic compact multi-component digest + raw locators for one execution."""
    pool_shim = SimpleNamespace(observations=observations)
    outcome_type, termination_reason = classify_outcome(pool_shim, record, read)
    name = task_display_name(task, record, read)
    events = extract_trajectory_events(record, read)
    flat_features, harness_signals = compute_trajectory_features(record, read, events=events, facts=facts)

    instruction_available = bool(task.instruction and task.instruction != 'Task instruction unavailable in retained evidence.')
    if not events and outcome_type in {'error', 'timeout'}:
        usable = False
        reason = 'empty_abnormal_execution'
    elif not events:
        usable = False
        reason = 'no_recorded_events'
    else:
        usable = True
        reason = 'sufficient_events'

    return {
        'kind': 'execution-digest-v1',
        'run_id': record.run_id,
        'task_id': record.task_id,
        'task_name': name,
        'instruction_available': instruction_available,
        'outcome': {
            'outcome_type': outcome_type,
            'termination_reason': termination_reason,
            'status': record.status,
            'elapsed_seconds': flat_features['elapsed_seconds'],
        },
        'usable_for_grouping': usable,
        'usability_reason': reason,
        'harness_signals': harness_signals,
        'features': flat_features,
        'locators': _locators(record),
    }


def read_or_build_digest(task, record, read, *, observations: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    """Read persisted evidence/digest.json when present, else build deterministically."""
    existing = read_json_artifact(record, DIGEST_PATH, read)
    if (isinstance(existing, dict) and existing.get('kind') == 'execution-digest-v1'
            and existing.get('run_id') == record.run_id and existing.get('task_id') == task.task_id
            and isinstance(existing.get('features'), dict) and isinstance(existing.get('harness_signals'), dict)
            and isinstance(existing.get('outcome'), dict) and existing['outcome'].get('status') == record.status
            and isinstance(existing.get('task_name'), str)
            and existing.get('locators') == _locators(record)
            and type(existing.get('usable_for_grouping')) is bool
            and isinstance(existing.get('usability_reason'), str)
            and all(type(existing['features'].get(key)) is int and existing['features'][key] >= 0
                    for key in ('total_events', 'tool_call_count', 'write_count', 'error_count'))
            and all(isinstance(existing['harness_signals'].get(key), dict)
                    for key in ('prompt_discipline', 'tool_friction', 'context_pressure',
                                'delegation_signals', 'termination_budget'))):
        outcome, reason = classify_outcome(SimpleNamespace(observations=observations), record, read)
        existing['outcome'].update(outcome_type=outcome, termination_reason=reason)
        return existing
    return build_execution_digest(task, record, read, observations=observations)


def build_import_health(tasks, records, observations, read) -> dict[str, Any]:
    """Build pool-level import health and funnel eligibility summary."""
    by_task = {t.task_id: t for t in tasks}
    index = ObservationIndex(observations)
    outcome_counts: Counter[str] = Counter()
    usable_count = 0
    low_signal_runs: list[dict[str, Any]] = []
    missing_instructions: list[str] = []

    for task in tasks:
        if not task.instruction or task.instruction == 'Task instruction unavailable in retained evidence.':
            missing_instructions.append(task.task_id)

    for rec in records:
        dig = read_or_build_digest(by_task[rec.task_id], rec, read, observations=index.for_run(rec.run_id))
        outcome_counts[dig['outcome']['outcome_type']] += 1
        if dig['usable_for_grouping']:
            usable_count += 1
        else:
            low_signal_runs.append({
                'run_id': rec.run_id,
                'task_id': rec.task_id,
                'outcome_type': dig['outcome']['outcome_type'],
                'reason': dig['usability_reason'],
            })

    return {
        'kind': 'import-health-v1',
        'total_tasks': len(tasks),
        'total_records': len(records),
        'usable_for_grouping': usable_count,
        'low_signal_or_empty': len(records) - usable_count,
        'missing_instructions': len(missing_instructions),
        'outcome_counts': dict(sorted(outcome_counts.items())),
        'low_signal_runs': low_signal_runs,
    }
