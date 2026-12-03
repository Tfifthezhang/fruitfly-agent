"""Offline and model-assisted causal-contrastive trajectory profilers."""
from __future__ import annotations

import json
import re
from typing import Any

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from ....evidence.trajectory import classify_outcome
from .features import extract_causal_digest

PROFILE_KIND = 'causal-contrastive-profiles'
CHECKPOINT_KIND = 'causal-contrastive-checkpoint'
PROTOCOL_ID = 'causal-contrastive-v1'


def offline_causal_profiles(pool, read_bytes, settings: dict[str, Any]) -> dict[str, Any]:
    """Build deterministic domain-agnostic causal profiles with zero model calls."""
    tasks_by_id = {t.task_id: t for t in pool.tasks}
    threshold = float(settings.get('near_miss_threshold', 0.7))
    entries = []
    for record in pool.records:
        task = tasks_by_id[record.task_id]
        dig = extract_causal_digest(pool, task, record, read_bytes, near_miss_threshold=threshold)
        causal = dig['causal']
        entries.append({
            'run_id': record.run_id,
            'task_id': record.task_id,
            'task_name': dig['task_name'],
            'outcome_type': dig['outcome']['outcome_type'],
            'termination_reason': dig['outcome']['termination_reason'],
            'reward': dig['reward'],
            'reward_stratum': dig['reward_stratum'],
            'primary_stage': causal['primary_stage'],
            'sub_mechanism': causal['sub_mechanism'],
            'stage_triggers': causal['stage_triggers'],
            'role_summary': causal['role_summary'],
            'confidence': causal['confidence'],
            'features': dig['features'],
            'harness_signals': dig['harness_signals'],
            'source': 'offline',
        })
    return {
        'kind': PROFILE_KIND,
        'protocol': PROTOCOL_ID,
        'producer': {'mode': 'offline', 'requests': 0, 'accepted': 0, 'fallback': len(entries), 'usage': []},
        'entries': entries,
    }


def validate_causal_profiles(doc: dict[str, Any], pool) -> dict[str, Any]:
    """Validate a supplied or generated causal-contrastive profiles document."""
    if not isinstance(doc, dict) or doc.get('kind') != PROFILE_KIND:
        raise ValueError('expected a causal-contrastive-profiles document')
    entries = doc.get('entries')
    if not isinstance(entries, list):
        raise ValueError('causal profiles require an entries list')
    pool_ids = {r.run_id for r in pool.records}
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or entry.get('run_id') not in pool_ids:
            raise ValueError('causal profile entry references unknown run_id')
        rid = entry['run_id']
        if rid in seen:
            raise ValueError('duplicate causal profile entry: ' + rid)
        seen.add(rid)
        if not isinstance(entry.get('primary_stage'), str) or not entry['primary_stage'].strip():
            raise ValueError('causal profile entry requires non-empty primary_stage')
    if seen != pool_ids:
        raise ValueError('causal profiles do not cover the exact pool')
    return doc


def _extract_json(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    fence = re.search(r'```(?:json)?\s*(\{.*\})\s*```', cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start, end = cleaned.find('{'), cleaned.rfind('}')
        if start != -1 and end > start:
            cleaned = cleaned[start:end + 1]
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


class CausalContrastiveProfiler:
    """Open-ended LLM mechanism profiler with deterministic offline fallback."""

    def __init__(self, config, artifacts, *, instruction: str, settings: dict[str, Any], identity: Any, sessions=None):
        from ....evidence.completion import model_completion
        self.config = config
        self.artifacts = artifacts
        self.instruction = instruction
        self.settings = settings
        self.identity = identity
        self.sessions = sessions
        self.complete = model_completion(config)

    async def profile(self, pool, services, *, checkpoint=None, retry_pending=False) -> dict[str, Any]:
        tasks_by_id = {t.task_id: t for t in pool.tasks}
        threshold = float(self.settings.get('near_miss_threshold', 0.7))
        max_reqs = int(self.settings.get('profile_max_requests', 100))
        max_chars = int(self.settings.get('profile_max_characters', 6500))

        prior_entries = {}
        if isinstance(checkpoint, dict) and checkpoint.get('kind') == CHECKPOINT_KIND:
            for item in checkpoint.get('entries', []):
                if isinstance(item, dict) and item.get('run_id'):
                    prior_entries[item['run_id']] = item

        entries = []
        usage_rows: list[dict[str, Any]] = []
        accepted = 0
        fallback = 0
        requests_made = 0

        for record in pool.records:
            if record.run_id in prior_entries and not retry_pending:
                entries.append(prior_entries[record.run_id])
                continue
            task = tasks_by_id[record.task_id]
            dig = extract_causal_digest(pool, task, record, self.artifacts.read_bytes, near_miss_threshold=threshold)
            offline_causal = dig['causal']
            if requests_made >= max_reqs:
                fallback += 1
                entries.append({
                    'run_id': record.run_id, 'task_id': record.task_id, 'task_name': dig['task_name'],
                    'outcome_type': dig['outcome']['outcome_type'],
                    'termination_reason': dig['outcome']['termination_reason'],
                    'reward': dig['reward'], 'reward_stratum': dig['reward_stratum'],
                    **offline_causal, 'features': dig['features'], 'harness_signals': dig['harness_signals'],
                    'source': 'offline',
                })
                continue

            payload = canonical_json({
                'task': (task.instruction or '')[:1200],
                'outcome': dig['outcome'],
                'reward': dig['reward'],
                'reward_stratum': dig['reward_stratum'],
                'harness_signals': dig['harness_signals'],
            })[:max_chars]
            services.check()
            requests_made += 1
            services.observe('model')
            raw = await self.complete(self.instruction, payload, signal=services.signal)
            text = raw if isinstance(raw, str) else getattr(raw, 'text', str(raw))
            parsed = _extract_json(text)
            if parsed and isinstance(parsed.get('primary_stage'), str) and parsed['primary_stage'].strip():
                accepted += 1
                stage_val = re.sub(r'[^a-z0-9_]+', '_', parsed['primary_stage'].strip().lower()).strip('_') or offline_causal['primary_stage']
                sub_val = str(parsed.get('sub_mechanism') or offline_causal['sub_mechanism'])
                triggers = parsed.get('stage_triggers') if isinstance(parsed.get('stage_triggers'), list) else [stage_val]
                summary = str(parsed.get('role_summary') or offline_causal['role_summary'])
                conf = str(parsed.get('confidence') or 'medium')
                entries.append({
                    'run_id': record.run_id, 'task_id': record.task_id, 'task_name': dig['task_name'],
                    'outcome_type': dig['outcome']['outcome_type'],
                    'termination_reason': dig['outcome']['termination_reason'],
                    'reward': dig['reward'], 'reward_stratum': dig['reward_stratum'],
                    'primary_stage': stage_val, 'sub_mechanism': sub_val,
                    'stage_triggers': triggers, 'role_summary': summary, 'confidence': conf,
                    'features': dig['features'], 'harness_signals': dig['harness_signals'],
                    'source': 'model',
                })
            else:
                fallback += 1
                entries.append({
                    'run_id': record.run_id, 'task_id': record.task_id, 'task_name': dig['task_name'],
                    'outcome_type': dig['outcome']['outcome_type'],
                    'termination_reason': dig['outcome']['termination_reason'],
                    'reward': dig['reward'], 'reward_stratum': dig['reward_stratum'],
                    **offline_causal, 'features': dig['features'], 'harness_signals': dig['harness_signals'],
                    'source': 'offline',
                })

        return {
            'kind': PROFILE_KIND,
            'protocol': PROTOCOL_ID,
            'producer': {'mode': 'model', 'requests': requests_made, 'accepted': accepted, 'fallback': fallback, 'usage': usage_rows},
            'entries': entries,
        }
