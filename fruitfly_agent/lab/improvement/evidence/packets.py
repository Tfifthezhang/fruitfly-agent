"""Build a backend-neutral reflection packet over one granted organization scope."""
import json
from typing import Any

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from .digest import DIGEST_PATH, read_or_build_digest


def reflection_packet(request, workspace, batch, guide):
    """Record every task, 5-dim execution digest, group role, and retrieval anchors."""
    references = workspace.references
    read = workspace.artifacts.read
    runs = {row['run_id']: row for row in json.loads(workspace.read('context/executions.json'))}
    observations = tuple(
        item for r in request.context if r.path == 'observations.json'
        for item in (json.loads(read(r.artifact_id)) if isinstance(json.loads(read(r.artifact_id)), list) else ())
    )

    group_context: dict[str, Any] | None = None
    roles_by_run: dict[str, dict[str, Any]] = {}
    for record in request.records:
        ctx_res = next((a for a in record.artifacts if a.path == 'grouping/context.json'), None)
        if ctx_res is not None:
            try:
                loaded = json.loads(read(ctx_res.artifact_id).decode('utf-8'))
                if isinstance(loaded, dict):
                    group_context = loaded
                    for row in loaded.get('members_detail', []):
                        if isinstance(row, dict) and isinstance(row.get('run_id'), str):
                            roles_by_run[row['run_id']] = row
                    break
            except (ValueError, UnicodeError, OSError):
                pass

    cards = []
    detailed = {item['task_id']: item for item in batch['tasks']}
    records = {record.run_id: record for record in request.records}
    for task in request.tasks:
        item = detailed.get(task.task_id)
        if item is None:
            cards.append({'task_id': task.task_id, 'input': None, 'executions': [],
                          'retention_status': 'no_detailed_execution'})
            continue
        executions = []
        for row in item['executions']:
            run_id = row['run_id']
            record = records[run_id]
            event_path = 'context/executions/' + run_id + '/evidence/events.json'
            digest_path = 'context/executions/' + run_id + '/' + DIGEST_PATH
            facts = runs[run_id]
            digest = read_or_build_digest(task, record, read, observations=observations)
            executions.append({
                'run_id': run_id,
                'status': row['status'],
                'output': _reference(row['output'], references),
                'events': _reference(event_path, references),
                'digest': _reference(digest_path, references),
                'sources': _reference(row['sources'], references),
                'observations': facts['observations'],
                'observation_supply': facts['observation_supply'],
                'execution_digest': digest,
                'group_role': roles_by_run.get(run_id),
            })
        cards.append({'task_id': item['task_id'], 'input': _reference(item['task'], references),
                      'executions': executions,
                      'retention_status': 'available' if executions else 'no_detailed_execution'})
    members = [{'task_id': task.task_id, 'material_id': task.material_id,
                'run_ids': [record.run_id for record in request.records if record.task_id == task.task_id]}
               for task in request.tasks]
    return {
        'packet_version': 2,
        'scope_id': content_hash(canonical_json(members)),
        'membership': members,
        'group_context': group_context,
        'cards': cards,
        'parent_applicability': 'unverified',
        'group_findings': guide['findings'],
        'coverage': {
            'tasks': len(members),
            'cards': len(cards),
            'cards_with_executions': sum(bool(card['executions']) for card in cards),
            'chronology': 'retrieve_granted_event_indexes',
        },
    }


def _reference(path, references):
    identity = references.get(path)
    return {'path': path, 'artifact_id': identity} if identity else None
