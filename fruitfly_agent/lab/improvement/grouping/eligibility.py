"""Execution identity, scope hashing, group context attachment, and material requirements."""
from __future__ import annotations

from dataclasses import replace
import json

from fruitfly_agent.improvement.contracts.tasks import Resource
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash

CONTEXT_PATH = 'grouping/context.json'


def execution_identity(task, record, read):
    if task.environment_id != 'retained-eval-evidence':
        return (record.harness_id, record.conditions_id)
    resource = next((r for r in record.artifacts if r.path == 'diagnostics/execution-identity.json'), None)
    if resource is None:
        return None
    value = json.loads(read(resource.artifact_id))
    from fruitfly_agent.improvement.contracts.versions import require_hash
    require_hash(value.get('harness'))
    require_hash(value.get('conditions'))
    return value['harness'], value['conditions']


def official_outcome(pool, record):
    outcomes = {o.get('semantics', {}).get('outcome') for o in pool.observations
                if isinstance(o, dict) and o.get('run_id') == record.run_id
                and o.get('semantics', {}).get('scope', 'execution') == 'execution'
                and o.get('eligible', True) is True}
    known = outcomes & {'met', 'unmet'}
    return next(iter(known)) if len(known) == 1 and record.status == 'completed' else 'unknown'


def analysis_eligible(record):
    """Official outcome and parent assurance never decide local readability."""
    return record.status in {'completed', 'error', 'timeout', 'cancelled'}


def scope_id(pool) -> str:
    """Stable hash of the frozen execution pool identity."""
    return content_hash(canonical_json({
        'tasks': [(t.task_id, t.material_id) for t in pool.tasks],
        'records': [(r.run_id, r.harness_id, r.conditions_id,
                     [(a.path, a.artifact_id) for a in r.artifacts if a.path != 'grouping/context.json'])
                    for r in pool.records],
    }))


def required_material_paths(record, read=None) -> set[str]:
    """Return required diagnostic/context paths when a record carries grouping context."""
    has_marker = any(r.path in {CONTEXT_PATH, 'grouping/mechanisms.json', 'grouping/signals.json'} for r in record.artifacts)
    if not has_marker:
        return set()
    candidates = {
        CONTEXT_PATH,
        'evidence/digest.json',
        'evidence/events.json',
        'diagnostics/execution-identity.json',
        'diagnostics/execution-facts.json',
        'diagnostics/termination.json',
        'diagnostics/outcome.json',
        'diagnostics/trajectory-status.json',
    }
    return {r.path for r in record.artifacts if r.path in candidates}


def attach_group_context(batch, decision, put):
    """Attach bounded group role/uncertainty context to every record in the composed batch."""
    quality = {key: value for key, value in decision['quality'].items()
               if key not in {'discrimination', 'excluded_hypotheses'}}
    value = {
        'quality': quality,
        'members': decision['members'],
        'parent': decision['parent'],
        'stage': decision.get('stage'),
        'evidence_purpose': decision.get('evidence_purpose'),
        'anchor_missing': decision.get('anchor_missing'),
        'anchor_reused': decision.get('anchor_reused'),
        'members_detail': decision.get('members_detail', []),
        'scope': 'A proposed learning batch; membership does not certify a fault or a safe patch.',
        'instruction': 'Separate observed facts, contrastive stage roles, and unconfirmed hypotheses. '
                       'Missing anchors leave regression boundaries unknown. Propose a bounded, '
                       'testable candidate when evidence is weak; do not invent a causal diagnosis.',
    }
    resource = Resource(CONTEXT_PATH, put(canonical_json(value).encode()), 'application/json', 'diagnostic')
    return replace(batch, records=tuple(
        replace(record, artifacts=tuple(r for r in record.artifacts if r.path != CONTEXT_PATH) + (resource,))
        for record in batch.records
    ))
