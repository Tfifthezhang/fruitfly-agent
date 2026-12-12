"""Bind cached labels to the source, request policy and exact prompt."""
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from .profiles import validate_labels


def restore(checkpoint, binding, keys, stages):
    if checkpoint is None:
        return {}
    if (not isinstance(checkpoint, dict) or any(checkpoint.get(k) != v for k, v in binding.items())
            or not isinstance(checkpoint.get('entries'), dict)):
        raise ValueError('profile checkpoint differs from the frozen pool or policy')
    cache = dict(checkpoint['entries'])
    for run_id, row in cache.items():
        if (run_id not in keys or not isinstance(row, dict) or row.get('key') != keys[run_id]
                or row.get('status') not in ('accepted', 'pending')):
            raise ValueError('invalid checkpoint entry or request identity')
        if row['status'] == 'accepted':
            validate_labels(row.get('result'), stages)
    return cache


def policy_binding(kind, protocol, scope, model, instruction, settings):
    return {'kind': kind, 'protocol': protocol, 'scope_id': scope,
            'policy': content_hash(canonical_json([model, instruction, settings]))}
