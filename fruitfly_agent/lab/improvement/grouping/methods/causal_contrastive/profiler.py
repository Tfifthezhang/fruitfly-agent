"""Offline and model-assisted causal-contrastive trajectory profilers."""
from __future__ import annotations

import json
import re
from typing import Any

from fruitfly_agent.runtime_spec.documents import package_document

from fruitfly_agent.improvement.contracts.versions import canonical_json
from ....evidence.observations import ObservationIndex
from ...profiling import ProfileRunner
from ...profiles import validate_profiles
from ...eligibility import scope_id
from .features import extract_causal_digest

PROFILE_KIND = 'causal-contrastive-profiles'
CHECKPOINT_KIND = 'causal-contrastive-checkpoint'
PROTOCOL_ID = 'causal-contrastive-v1'


def _prepare(pool, read_bytes, settings, *, model=True):
    """Build deterministic domain-agnostic causal profiles with zero model calls."""
    tasks_by_id = {t.task_id: t for t in pool.tasks}
    threshold = settings['near_miss_threshold']
    index = ObservationIndex(pool.observations)
    prompts = {}
    entries = []
    for record in pool.records:
        task = tasks_by_id[record.task_id]
        dig = extract_causal_digest(index, task, record, read_bytes, near_miss_threshold=threshold)
        if model:
            prompts[record.run_id] = canonical_json({
                'task': task.instruction[:1200], 'outcome': dig['outcome'], 'reward': dig['reward'],
                'reward_stratum': dig['reward_stratum'], 'harness_signals': dig['harness_signals'],
            })[:settings['profile_max_characters']]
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
        'scope_id': scope_id(pool),
    }, prompts


def offline_causal_profiles(pool, read_bytes, settings):
    return _prepare(pool, read_bytes, settings, model=False)[0]


def validate_causal_profiles(doc, pool, *, read=None, settings=None):
    if settings is None:
        settings = package_document(__package__, 'defaults.yaml')[0]['parameters']['settings']
    return validate_profiles(doc, offline_causal_profiles(pool, read, settings))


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


class CausalContrastiveProfiler(ProfileRunner):
    checkpoint_kind = CHECKPOINT_KIND
    prepare = staticmethod(_prepare)

    @staticmethod
    def parse(raw, row):
        value = _extract_json(raw)
        if not value or not isinstance(value.get('primary_stage'), str):
            raise ValueError('invalid primary stage')
        stage = re.sub(r'[^a-z0-9_]+', '_', value['primary_stage'].lower()).strip('_')
        return {'primary_stage': stage, 'stage_triggers': value.get('stage_triggers', [stage]),
                'sub_mechanism': value.get('sub_mechanism', row['sub_mechanism']),
                'role_summary': value.get('role_summary', row['role_summary']),
                'confidence': value.get('confidence', 'medium')}
