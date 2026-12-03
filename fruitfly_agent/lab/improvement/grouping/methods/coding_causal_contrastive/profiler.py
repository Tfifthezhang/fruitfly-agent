"""Lightweight 4-stage semantic profiler with forgiving JSON parsing and checkpointing."""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash

from ...eligibility import scope_id
from .digest import STAGES, VALID_STAGES, extract_digest_for_pool

PROFILE_KIND = 'stage-contrastive-profiles'
CHECKPOINT_KIND = 'stage-contrastive-checkpoint'
PROTOCOL_ID = 'stage-contrastive-v1'


def parse_stage_reply(text: str) -> dict[str, Any]:
    """Parse one compact JSON classification, tolerating markdown code fences."""
    cleaned = text.strip()
    fence = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find('{')
        end = cleaned.rfind('}')
        if start != -1 and end > start:
            cleaned = cleaned[start:end + 1]
    value = json.loads(cleaned)
    if not isinstance(value, dict):
        raise ValueError('stage reply must be a JSON object')

    primary = str(value.get('primary_stage') or '').strip().lower()
    if primary not in VALID_STAGES:
        raise ValueError('invalid primary_stage: ' + primary)

    sub = str(value.get('sub_mechanism') or '').strip().lower()
    sub = re.sub(r'[^a-z0-9_]+', '_', sub).strip('_')[:64] or (primary + '_signal')

    raw_triggers = value.get('stage_triggers', [])
    if not isinstance(raw_triggers, list):
        raw_triggers = []
    triggers = []
    for item in raw_triggers:
        s = str(item).strip().lower()
        if s in STAGES and s not in triggers:
            triggers.append(s)
    if primary in STAGES and primary not in triggers:
        triggers.insert(0, primary)

    summary = ' '.join(str(value.get('role_summary') or '').split())[:400]
    if not summary:
        summary = f'Classified as {primary}/{sub}.'

    conf = str(value.get('confidence') or 'medium').strip().lower()
    if conf not in {'high', 'medium', 'low'}:
        conf = 'medium'

    return {
        'primary_stage': primary,
        'sub_mechanism': sub,
        'stage_triggers': triggers,
        'role_summary': summary,
        'confidence': conf,
    }


def offline_stage_profiles(pool, read, settings: dict[str, Any]) -> dict[str, Any]:
    """Produce deterministic 4-stage profiles with zero model requests."""
    tasks = {t.task_id: t for t in pool.tasks}
    max_chars = int(settings.get('profile_max_characters', 6000))
    entries = []
    for record in sorted(pool.records, key=lambda r: r.run_id):
        digest = extract_digest_for_pool(pool, tasks[record.task_id], record, read, max_characters=max_chars)
        entries.append({
            'run_id': record.run_id,
            'task_id': record.task_id,
            'task_name': digest['task_name'],
            'outcome_type': digest['outcome_type'],
            'termination_reason': digest['termination_reason'],
            **digest['offline_profile'],
            'source': 'offline',
            'features': digest['features'],
        })
    return {
        'kind': PROFILE_KIND,
        'protocol': PROTOCOL_ID,
        'scope_id': scope_id(pool),
        'producer': {'mode': 'offline', 'requests': 0, 'usage': [], 'accepted': 0, 'fallback': len(entries)},
        'entries': entries,
    }


def validate_stage_profiles(document: dict[str, Any], pool) -> dict[str, Any]:
    """Validate a supplied or generated stage-contrastive profiles document."""
    if not isinstance(document, dict) or document.get('kind') != PROFILE_KIND:
        raise ValueError('expected a stage-contrastive-profiles document')
    if document.get('scope_id') != scope_id(pool):
        raise ValueError('stage profiles scope differs from the frozen pool')
    entries = document.get('entries')
    if not isinstance(entries, list):
        raise ValueError('stage profiles require an entries list')
    known_runs = {r.run_id for r in pool.records}
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or entry.get('run_id') not in known_runs:
            raise ValueError('stage profile references unknown execution')
        if entry['run_id'] in seen:
            raise ValueError('duplicate stage profile for execution')
        seen.add(entry['run_id'])
        if entry.get('primary_stage') not in VALID_STAGES:
            raise ValueError('invalid stage in profile entry')
    return document


class StageContrastiveProfiler:
    """Lightweight 1-call-per-execution 4-stage semantic tagger with checkpointing."""

    def __init__(self, config, artifacts, *, instruction: str, settings: dict[str, Any], identity: dict[str, Any], sessions=None):
        from ....evidence.completion import model_completion
        self.config = config
        self.artifacts = artifacts
        self.instruction = instruction
        self.settings = settings
        self.identity = identity
        self.complete = model_completion(config)
        self.sessions = sessions

    async def profile(self, pool, services, *, checkpoint=None, retry_pending: bool = False, compiled=None) -> dict[str, Any]:
        if self.sessions is not None:
            async with self.sessions(services=services) as transcript:
                return await self._profile(pool, services, transcript, checkpoint)
        return await self._profile(pool, services, None, checkpoint)

    async def _profile(self, pool, services, transcript, checkpoint) -> dict[str, Any]:
        source_scope = scope_id(pool)
        cache: dict[str, dict[str, Any]] = {}
        if checkpoint is not None:
            if not isinstance(checkpoint, dict) or checkpoint.get('kind') != CHECKPOINT_KIND or checkpoint.get('scope_id') != source_scope:
                raise ValueError('stage checkpoint differs from the frozen pool')
            cache = dict(checkpoint.get('entries', {}))

        tasks = {t.task_id: t for t in pool.tasks}
        max_chars = int(self.settings.get('profile_max_characters', 6000))
        max_requests = int(self.settings.get('profile_max_requests', 100))

        # Order: terminal_fail first, then timeout/error, then pass (deterministic tie-break by run_id).
        order_rank = {'terminal_fail': 0, 'timeout': 1, 'error': 2, 'pass': 3}
        digests = []
        for record in sorted(pool.records, key=lambda r: r.run_id):
            d = extract_digest_for_pool(pool, tasks[record.task_id], record, self.artifacts.read, max_characters=max_chars)
            digests.append((order_rank.get(d['outcome_type'], 4), record.run_id, d))
        digests.sort(key=lambda row: (row[0], row[1]))

        entries: list[dict[str, Any]] = []
        usage_list: list[dict[str, Any]] = []
        requests = 0
        accepted = 0
        fallback = 0
        errors: list[dict[str, str]] = []

        # Separate cached vs pending requests so we can run bounded concurrent model calls.
        to_query: list[tuple[str, str, dict[str, Any]]] = []
        resolved_by_run: dict[str, tuple[dict[str, Any], str]] = {}
        for _, run_id, digest in digests:
            key = content_hash(canonical_json({
                'protocol': PROTOCOL_ID,
                'model': self.identity,
                'instruction': self.instruction,
                'run_id': run_id,
                'digest': digest['compact_text'],
            }))
            cached = cache.get(key)
            if cached and cached.get('status') == 'accepted':
                resolved_by_run[run_id] = (cached['result'], 'model_cached')
                accepted += 1
            elif len(to_query) < max_requests:
                to_query.append((key, run_id, digest))
            else:
                resolved_by_run[run_id] = (digest['offline_profile'], 'budget_offline')
                fallback += 1

        sem = asyncio.Semaphore(4)

        async def _call_one(key: str, run_id: str, digest: dict[str, Any]):
            nonlocal requests, accepted, fallback
            async with sem:
                requests += 1
                captured: dict[str, Any] = {}

                def _retain(result):
                    captured['text'] = result.text if hasattr(result, 'text') else str(result)
                    captured['usage'] = (result.usage.to_dict() if hasattr(result, 'usage') and hasattr(result.usage, 'to_dict')
                                         else (result.usage if hasattr(result, 'usage') and isinstance(result.usage, dict) else None))
                    if transcript is not None and hasattr(result, 'to_dict'):
                        transcript.append('message', {'message': result.to_dict()}, sync=True)

                last_exc: Exception | None = None
                text = ''
                for attempt in range(2):
                    captured.clear()
                    try:
                        raw = await self.complete(
                            self.instruction,
                            digest['compact_text'],
                            signal=getattr(services, 'signal', None),
                            on_response=_retain,
                        )
                        text = captured.get('text') or (raw if isinstance(raw, str) else getattr(raw, 'text', str(raw))) or ''
                        if text.strip():
                            last_exc = None
                            break
                        last_exc = ValueError('empty model response')
                    except (PermissionError, OSError):
                        raise
                    except Exception as exc:
                        last_exc = exc
                if last_exc is not None:
                    resolved_by_run[run_id] = (digest['offline_profile'], 'fallback_offline')
                    fallback += 1
                    errors.append({'run_id': run_id, 'reason': str(last_exc)[:240]})
                    return
                if captured.get('usage'):
                    usage_list.append(captured['usage'])
                try:
                    parsed = parse_stage_reply(text)
                    cache[key] = {'status': 'accepted', 'run_id': run_id, 'result': parsed}
                    resolved_by_run[run_id] = (parsed, 'model')
                    accepted += 1
                except ValueError as exc:
                    resolved_by_run[run_id] = (digest['offline_profile'], 'fallback_offline')
                    fallback += 1
                    errors.append({'run_id': run_id, 'reason': 'parse_error: ' + str(exc)[:200]})

        if to_query:
            await asyncio.gather(*(_call_one(k, rid, dig) for k, rid, dig in to_query))

        for _, run_id, digest in digests:
            parsed, source = resolved_by_run[run_id]
            entries.append({
                'run_id': run_id,
                'task_id': digest['task_id'],
                'task_name': digest['task_name'],
                'outcome_type': digest['outcome_type'],
                'termination_reason': digest['termination_reason'],
                **parsed,
                'source': source,
                'features': digest['features'],
            })

        entries.sort(key=lambda e: e['run_id'])
        checkpoint_doc = {
            'kind': CHECKPOINT_KIND,
            'protocol': PROTOCOL_ID,
            'scope_id': source_scope,
            'entries': cache,
        }
        checkpoint_ref = self.artifacts.put(canonical_json(checkpoint_doc).encode('utf-8'))
        return {
            'kind': PROFILE_KIND,
            'protocol': PROTOCOL_ID,
            'scope_id': source_scope,
            'producer': {
                'mode': 'model',
                'model': self.identity,
                'requests': requests,
                'accepted': accepted,
                'fallback': fallback,
                'errors': errors,
                'usage': usage_list,
                'checkpoint': checkpoint_ref,
            },
            'entries': entries,
        }
