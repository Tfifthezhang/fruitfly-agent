"""Lightweight 4-stage semantic profiler with forgiving JSON parsing and checkpointing."""
from __future__ import annotations

import json
import re
from typing import Any

from fruitfly_agent.runtime_spec.documents import package_document

from ....evidence.observations import ObservationIndex
from ...profiling import ProfileRunner
from ...profiles import validate_profiles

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


def _prepare(pool, read, settings, *, model=True):
    """Produce deterministic 4-stage profiles with zero model requests."""
    tasks = {t.task_id: t for t in pool.tasks}
    max_chars = settings['profile_max_characters']
    index = ObservationIndex(pool.observations)
    prompts = {}
    entries = []
    for record in sorted(pool.records, key=lambda r: r.run_id):
        digest = extract_digest_for_pool(index, tasks[record.task_id], record, read,
                                         max_characters=max_chars, include_prompt=model)
        if model:
            prompts[record.run_id] = digest['compact_text']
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
    }, prompts


def offline_stage_profiles(pool, read, settings):
    return _prepare(pool, read, settings, model=False)[0]


def validate_stage_profiles(document, pool, *, read=None, settings=None):
    if settings is None:
        settings = package_document(__package__, 'defaults.yaml')[0]['parameters']['settings']
    return validate_profiles(document, offline_stage_profiles(pool, read, settings), stages=VALID_STAGES)


class StageContrastiveProfiler(ProfileRunner):
    checkpoint_kind = CHECKPOINT_KIND
    concurrency = 4
    attempts = 2
    stages = VALID_STAGES

    @staticmethod
    def prepare(pool, read, settings):
        document, prompts = _prepare(pool, read, settings)
        rank = {'terminal_fail': 0, 'timeout': 1, 'error': 2, 'pass': 3}
        ordered = sorted(document['entries'], key=lambda row: (rank[row['outcome_type']], row['run_id']))
        return document, {r['run_id']: prompts[r['run_id']] for r in ordered}

    @staticmethod
    def parse(raw, row):
        return parse_stage_reply(raw)
