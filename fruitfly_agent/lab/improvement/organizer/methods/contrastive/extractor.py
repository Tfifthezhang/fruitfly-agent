"""Deterministic contrastive event-slice extraction for small grouped batches."""
from __future__ import annotations

import json
from typing import Any

from fruitfly_agent.improvement.contracts.versions import canonical_json
from ....evidence.digest import read_or_build_digest
from ....evidence.provenance import retain_span
from ....evidence.trajectory import (
    classify_outcome,
    extract_timing_and_artifacts,
    extract_trajectory_events,
    task_display_name,
)


def _select_critical_events(events: list[dict[str, Any]], max_events: int) -> list[dict[str, Any]]:
    """Select the highest-signal events (head, errors, writes, long timeouts, tail)."""
    if len(events) <= max_events:
        return events
    head_n = min(3, max_events // 4 or 1)
    tail_n = min(5, max_events // 3 or 2)
    chosen = set(range(head_n)) | set(range(max(0, len(events) - tail_n), len(events)))

    middle_priority: list[int] = []
    for idx, ev in enumerate(events):
        if idx in chosen:
            continue
        txt = (ev.get('text') or '').lower()
        tool = (ev.get('tool') or '').lower()
        if (
            ev.get('is_error')
            or tool in {'write', 'edit'}
            or 'timeout=' in txt
            or 'action=poll' in txt
            or 'action=start' in txt
            or '>' in txt
        ):
            middle_priority.append(idx)

    slots = max(0, max_events - len(chosen))
    if len(middle_priority) > slots and slots > 0:
        step = len(middle_priority) / slots
        middle_priority = [middle_priority[int(k * step)] for k in range(slots)]
    else:
        middle_priority = middle_priority[:slots]
    chosen.update(middle_priority)
    return [events[i] for i in sorted(chosen)]


def build_contrastive_dossier(
    request,
    workspace,
    artifacts,
    *,
    max_events: int | None = 16,
    lossless: bool = False,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Extract per-execution contrastive slices and register attributable citations."""
    tasks = {t.task_id: t for t in request.tasks}
    read = artifacts.read

    # Parse grouping/context.json if attached by group stage.
    group_meta: dict[str, Any] = {}
    for rec in request.records:
        ctx_res = next((a for a in rec.artifacts if a.path == 'grouping/context.json'), None)
        if ctx_res is not None:
            try:
                group_meta = json.loads(read(ctx_res.artifact_id).decode('utf-8'))
                break
            except (ValueError, UnicodeError, OSError):
                pass

    # Infer member roles (failure vs success_anchor) from observations & status.
    pool_shim = type('_Pool', (), {
        'tasks': request.tasks,
        'records': request.records,
        'observations': (),
    })()
    obs_res = next((r for r in request.context if r.path == 'observations.json'), None)
    if obs_res is not None:
        try:
            obs_data = json.loads(read(obs_res.artifact_id).decode('utf-8'))
            if isinstance(obs_data, list):
                pool_shim.observations = tuple(obs_data)
        except (ValueError, UnicodeError, OSError):
            pass

    members: list[dict[str, Any]] = []
    citation_map: list[dict[str, str]] = []
    obs_tuple = tuple(pool_shim.observations)
    roles_by_run = {
        row['run_id']: row
        for row in group_meta.get('members_detail', [])
        if isinstance(row, dict) and isinstance(row.get('run_id'), str)
    }

    for rec in request.records:
        task = tasks[rec.task_id]
        digest = read_or_build_digest(task, rec, read, observations=obs_tuple)
        outcome_type, termination_reason = classify_outcome(pool_shim, rec, read)
        name = task_display_name(task, rec, read)
        is_lossless = bool(lossless) or max_events is None or max_events == 0
        events = extract_trajectory_events(rec, read, full_text=is_lossless)
        elapsed_s, unfinished, captured_files = extract_timing_and_artifacts(rec, read)
        critical = events if is_lossless else _select_critical_events(events, max_events)

        role_meta = roles_by_run.get(rec.run_id) or {}
        role = role_meta.get('role') or ('success_anchor' if outcome_type == 'pass' else 'failure')
        member_slice = {
            'run_id': rec.run_id,
            'task_id': rec.task_id,
            'task_name': name,
            'role': role,
            'primary_stage': role_meta.get('primary_stage'),
            'sub_mechanism': role_meta.get('sub_mechanism'),
            'status': rec.status,
            'outcome_type': outcome_type,
            'termination_reason': termination_reason,
            'elapsed_seconds': elapsed_s,
            'instruction_summary': ' '.join((task.instruction or '').split())[:(2400 if is_lossless else 700)],
            'total_events': len(events),
            'retained_events': len(critical),
            'lossless': is_lossless,
            'unfinished_calls': unfinished,
            'captured_files': captured_files[:(32 if is_lossless else 8)],
            'harness_signals': digest['harness_signals'],
            'locators': digest['locators'],
            'critical_events': [
                {
                    k: ev[k]
                    for k in ('step', 'kind', 'tool', 'is_error', 'text', 'truncated', 'raw_len')
                    if k in ev
                }
                for ev in critical
            ],
            'final_output_snippet': ' '.join((rec.output or '').split())[:(1200 if is_lossless else 400)],
        }
        path = f'context/contrastive/{rec.run_id}.json'
        text = canonical_json(member_slice)
        art_id = artifacts.put(text.encode('utf-8'))
        workspace.references[path] = art_id
        workspace.access.grant([path])
        workspace.access.provided(path, text)
        retain_span(workspace, path, art_id, 0, len(text))
        cid = next(
            v['citation_id']
            for (p, _), v in workspace.source_spans.items()
            if p == path
        )
        workspace.provided_paths.setdefault(path, set()).add(cid)
        workspace.provided_ids.add(cid)
        citation_map.append({'run_id': rec.run_id, 'role': role, 'task_name': name, 'path': path, 'citation_id': cid})
        members.append(member_slice)

    dossier = {
        'kind': 'contrastive-dossier-v1',
        'invocation_instruction': request.instruction,
        'group_context': group_meta,
        'failures': [m for m in members if m['role'] == 'failure'],
        'success_anchors': [m for m in members if m['role'] == 'success_anchor'],
        'citation_map': citation_map,
    }
    dossier_path = 'context/contrastive/dossier.json'
    dossier_text = canonical_json(dossier)
    dossier_id = artifacts.put(dossier_text.encode('utf-8'))
    workspace.references[dossier_path] = dossier_id
    workspace.access.grant([dossier_path])
    workspace.access.provided(dossier_path, dossier_text)
    retain_span(workspace, dossier_path, dossier_id, 0, len(dossier_text))
    d_cid = next(
        v['citation_id']
        for (p, _), v in workspace.source_spans.items()
        if p == dossier_path
    )
    workspace.provided_paths.setdefault(dossier_path, set()).add(d_cid)
    workspace.provided_ids.add(d_cid)
    citation_map.append({'run_id': '', 'role': 'dossier', 'task_name': 'all', 'path': dossier_path, 'citation_id': d_cid})
    return dossier, citation_map
