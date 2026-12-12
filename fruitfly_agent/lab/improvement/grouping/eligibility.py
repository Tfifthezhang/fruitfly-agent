"""Execution identity, scope hashing, group context attachment, and material requirements."""
from __future__ import annotations

from dataclasses import replace
import json

from fruitfly_agent.improvement.contracts.tasks import Resource
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash

from ..evidence.investigation import CONTEXT_PATH, required_material_paths as required_material_paths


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


def scope_id(pool) -> str:
    """Stable hash of the frozen execution pool identity."""
    return content_hash(canonical_json({
        'observations': pool.observations,
        'tasks': [(t.task_id, t.material_id) for t in pool.tasks],
        'records': [(r.run_id, r.task_id, r.material_id, r.harness_id, r.conditions_id, r.status, content_hash(r.output),
                     [(a.path, a.artifact_id) for a in r.artifacts if a.path != 'grouping/context.json'])
                    for r in pool.records],
    }))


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
