"""Shared read-only trajectory event, outcome, and timing extraction helpers."""
from __future__ import annotations

import json
import re
from typing import Any

from .observations import official_outcome

_TIMEOUT_RE = re.compile(r'timeout|timed\s*out|deadline|AgentTimeoutError', re.IGNORECASE)


def read_json_artifact(record, path: str, read) -> dict[str, Any] | None:
    resource = next((r for r in record.artifacts if r.path == path), None)
    if resource is None or read is None:
        return None
    try:
        data = json.loads(read(resource.artifact_id).decode('utf-8'))
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeError, OSError, TypeError):
        return None


def classify_outcome(pool, record, read) -> tuple[str, str]:
    """Return (outcome_type, termination_reason) without discarding timeouts/errors."""
    outcome = official_outcome(pool, record)
    if record.status == 'completed':
        if outcome == 'met':
            return 'pass', 'completed_pass'
        if outcome == 'unmet':
            return 'terminal_fail', 'completed_unmet'
        return 'terminal_fail', 'completed_unknown_outcome'
    outcome_doc = read_json_artifact(record, 'diagnostics/outcome.json', read) or {}
    raw_error = outcome_doc.get('error')
    err_obj = raw_error if isinstance(raw_error, dict) else {}
    termination = read_json_artifact(record, 'diagnostics/termination.json', read) or {}
    process = read_json_artifact(record, 'agent/0/process.json', read) or {}
    status_doc = read_json_artifact(record, 'agent/0/trajectory-status.json', read) or {}
    if err_obj.get('timed_out') is True or str(err_obj.get('type') or '') == 'AgentTimeoutError':
        summary = str(err_obj.get('summary') or 'AgentTimeoutError')
        return 'timeout', summary
    reason_parts = [
        str(err_obj.get('type') or ''),
        str(err_obj.get('summary') or ''),
        str(termination.get('termination_reason') or termination.get('reason') or ''),
        str(termination.get('exception') or ''),
        str(termination.get('error') or ''),
        str(process.get('exception') or ''),
        str(process.get('status') or ''),
        str(status_doc.get('status') or ''),
        str(record.output or '')[:300],
    ]
    joined = ' '.join(p for p in reason_parts if p).strip()
    if record.status == 'timeout' or _TIMEOUT_RE.search(joined):
        return 'timeout', str(err_obj.get('summary') or 'timeout')
    return 'error', str(err_obj.get('type') or err_obj.get('summary') or record.status or 'error')


def task_display_name(task, record, read) -> str:
    """Extract a readable short task name when available."""
    task_doc = read_json_artifact(record, 'diagnostics/task.json', read)
    if isinstance(task_doc, dict):
        for key in ('name', 'task_name', 'title'):
            val = task_doc.get(key)
            if isinstance(val, str) and val.strip():
                short = val.strip().rsplit('/', 1)[-1]
                if short and not short.startswith('archive-'):
                    return short
    events = read_json_artifact(record, 'evidence/events.json', read)
    if events and isinstance(events.get('events'), list):
        for ev in events['events']:
            orig = ev.get('original_source') if isinstance(ev, dict) else None
            path = orig.get('path', '') if isinstance(orig, dict) else ''
            match = re.search(r'(?:terminal-bench|workbuddy|harbor/[^/]+)/([^/]+?)__', path)
            if match:
                return match.group(1)
    first_line = (task.instruction or '').strip().splitlines()[0] if task.instruction else ''
    first_line = re.sub(r'^#+\s*', '', first_line).strip()
    if first_line and len(first_line) <= 72:
        return first_line
    return task.task_id


def _format_tool_input(block: dict[str, Any], read, *, full_text: bool = False) -> tuple[str, str | None]:
    raw_args = block.get('arguments')
    if raw_args is None:
        raw_args = block.get('input')
    if raw_args is None and block.get('body_artifact_id') and read is not None:
        try:
            raw_args = read(block['body_artifact_id']).decode('utf-8', errors='replace')
        except (OSError, ValueError, KeyError, TypeError):
            raw_args = ''

    parsed: dict[str, Any] | None = None
    if isinstance(raw_args, dict):
        parsed = raw_args
    elif isinstance(raw_args, str) and raw_args.strip():
        try:
            obj = json.loads(raw_args)
            if isinstance(obj, dict):
                parsed = obj
        except ValueError:
            parsed = None

    if parsed is not None:
        write_path = parsed.get('path') if isinstance(parsed.get('path'), str) else None
        if 'command' in parsed:
            cmd = str(parsed.get('command') or '')
            extras = []
            if parsed.get('action') and parsed.get('action') != 'run':
                extras.append(f'action={parsed["action"]}')
            if parsed.get('timeout') is not None:
                extras.append(f'timeout={parsed["timeout"]}')
            prefix = f'[{" ".join(extras)}] ' if extras else ''
            return prefix + cmd, write_path
        if 'path' in parsed:
            action = parsed.get('action') or ''
            if full_text:
                parts = []
                for k in ('content', 'old_text', 'new_text', 'old_string', 'new_string'):
                    if k in parsed and parsed.get(k) is not None:
                        val = str(parsed.get(k))
                        snippet = val[:1200] + (f'...[truncated {len(val)} chars]' if len(val) > 1200 else '')
                        parts.append(f'{k}={snippet}')
                extra = (' ' + ' | '.join(parts)) if parts else ''
            else:
                extra = f' ({len(str(parsed.get("content") or ""))} chars)' if 'content' in parsed else ''
            return f'{action + " " if action else ""}{parsed["path"]}{extra}', write_path
        return json.dumps(parsed, ensure_ascii=False)[:(1600 if full_text else 400)], write_path

    return str(raw_args or ''), None


def extract_trajectory_events(record, read, *, full_text: bool = False) -> list[dict[str, Any]]:
    """Parse tool calls, results, and assistant turns from reading-trajectory.jsonl or events.json."""
    resource = next((r for r in record.artifacts if r.path == 'agent/0/reading-trajectory.jsonl'), None)
    if resource is not None and read is not None:
        try:
            lines = read(resource.artifact_id).decode('utf-8', errors='replace').splitlines()
        except (OSError, ValueError, TypeError):
            lines = []
        parsed: list[dict[str, Any]] = []
        for idx, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            msg = row.get('message') if isinstance(row, dict) else None
            if not isinstance(msg, dict):
                continue
            role = msg.get('role', '')
            content = msg.get('content', [])
            if isinstance(content, str):
                cap = 1500 if full_text else 300
                ev = {
                    'step': idx, 'kind': role or 'text', 'tool': None,
                    'text': content[:cap], 'is_error': False, 'call_id': None, 'path': None,
                }
                if full_text and len(content) > cap:
                    ev['truncated'] = True
                    ev['raw_len'] = len(content)
                parsed.append(ev)
                continue
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get('type', '')
                if btype in {'toolCall', 'tool_call'}:
                    name = str(block.get('name') or block.get('tool_name') or 'tool')
                    text, path = _format_tool_input(block, read, full_text=full_text)
                    cap = 2400 if full_text else 420
                    ev = {
                        'step': idx, 'kind': 'toolCall', 'tool': name,
                        'text': text[:cap], 'is_error': False,
                        'call_id': block.get('id') or block.get('call_id'), 'path': path,
                    }
                    if full_text and len(text) > cap:
                        ev['truncated'] = True
                        ev['raw_len'] = len(text)
                    parsed.append(ev)
                elif btype in {'toolResult', 'tool_result'} or role == 'toolResult':
                    is_err = bool(block.get('isError') or block.get('is_error') or msg.get('isError'))
                    txt = str(block.get('text') or block.get('content') or '')
                    if not is_err and re.search(
                        r'(exit code [1-9]|traceback|error:|failed|command not found|no such file|timed out)',
                        txt[:500], re.IGNORECASE,
                    ):
                        is_err = True
                    cap = 2000 if full_text else 280
                    ev = {
                        'step': idx, 'kind': 'toolResult', 'tool': str(msg.get('toolName') or ''),
                        'text': txt[:cap], 'is_error': is_err,
                        'call_id': msg.get('toolCallId') or block.get('toolCallId'), 'path': None,
                    }
                    if full_text and len(txt) > cap:
                        ev['truncated'] = True
                        ev['raw_len'] = len(txt)
                    parsed.append(ev)
                elif btype == 'text' and role == 'assistant':
                    txt = str(block.get('text') or '').strip()
                    if txt:
                        cap = 1500 if full_text else 300
                        ev = {
                            'step': idx, 'kind': 'assistant', 'tool': None,
                            'text': txt[:cap], 'is_error': False, 'call_id': None, 'path': None,
                        }
                        if full_text and len(txt) > cap:
                            ev['truncated'] = True
                            ev['raw_len'] = len(txt)
                        parsed.append(ev)
        if parsed:
            return parsed

    events_doc = read_json_artifact(record, 'evidence/events.json', read)
    if not events_doc or not isinstance(events_doc.get('events'), list):
        return []
    fallback: list[dict[str, Any]] = []
    for idx, ev in enumerate(events_doc['events']):
        if not isinstance(ev, dict):
            continue
        kind = str(ev.get('kind') or '')
        if kind not in {'toolCall', 'toolResult', 'assistant'}:
            continue
        text = ''
        body_id = ev.get('body_artifact_id') or ev.get('artifact_id')
        if body_id and read is not None:
            try:
                raw = read(body_id).decode('utf-8', errors='replace')
                start, end = ev.get('start'), ev.get('end')
                fb_cap = 2000 if full_text else 350
                if isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(raw):
                    seg = raw[start:end]
                else:
                    seg = raw
                text = seg[:fb_cap]
            except (OSError, ValueError, KeyError, TypeError):
                text = ''
        fallback.append({
            'step': idx, 'kind': kind, 'tool': ev.get('tool_name'),
            'text': text, 'is_error': bool(ev.get('is_error')),
            'call_id': ev.get('tool_call_id'), 'path': None,
        })
    return fallback


def extract_timing_and_artifacts(record, read) -> tuple[float | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (elapsed_seconds, unfinished_tool_calls, captured_files) from standard diagnostics."""
    outcome_doc = read_json_artifact(record, 'diagnostics/outcome.json', read) or {}
    facts_doc = read_json_artifact(record, 'execution-facts.json', read) or {}
    elapsed = outcome_doc.get('agent_elapsed_seconds')
    if elapsed is None:
        elapsed = facts_doc.get('elapsed_seconds')
    try:
        elapsed_f = round(float(elapsed), 1) if elapsed is not None else None
    except (TypeError, ValueError):
        elapsed_f = None

    ops = read_json_artifact(record, 'agent/0/operations.json', read) or {}
    unfinished = [
        {'stage': row.get('stage'), 'tool_name': row.get('tool_name'), 'tool_call_id': row.get('tool_call_id')}
        for row in (ops.get('unfinished', []) if isinstance(ops.get('unfinished'), list) else [])
        if isinstance(row, dict) and row.get('tool_call_id')
    ]
    cap = read_json_artifact(record, 'diagnostics/capture-manifest.json', read) or {}
    captured_files = [
        {'path': entry.get('path'), 'change': entry.get('change'), 'status': entry.get('status')}
        for entry in (cap.get('files', []) if isinstance(cap.get('files'), list) else [])
        if isinstance(entry, dict) and entry.get('path')
    ]
    return elapsed_f, unfinished, captured_files
