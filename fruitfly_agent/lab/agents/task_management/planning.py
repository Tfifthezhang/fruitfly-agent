"""Apply changes to an unpublished plan copy."""
import re
import json
from .transitions import check_text, invalidate, find


def unique_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError('duplicate expected JSON field')
    return value


def apply_changes(state, args, previous, can_verify):
    args = dict(args)
    for action in args.get('message_actions', []):
        source, kind = action['source'], action['kind']
        if source not in state['pending_sources']:
            raise ValueError('unknown correction')
        state.setdefault('message_kinds', {})[source] = kind
        if kind in ('uncertain', 'new_objective'):
            continue
        if kind in ('feedback', 'requirement', 'correction', 'constraint'):
            field = 'constraints' if kind == 'constraint' else 'requirements'
            args[field] = [*args.get(field, []), check_text(action.get('text'))]
        state['pending_sources'].remove(source)
        if kind == 'question':
            state.setdefault('questions', []).append(source)
    affected = args.get('affected_items', [])
    for key in affected:
        find(state, key)
    for field in ('constraints', 'requirements'):
        for text in args.get(field, []):
            text = check_text(text)
            if text not in state[field]:
                state[field].append(text)
                invalidate(state, affected or [i['id'] for i in state['items']])
    for spec in args.get('items', []):
        required = spec.get('required_tools', [])
        if len(required) > 16 or len(set(required)) != len(required):
            raise ValueError('provide up to 16 distinct required tools')
        for name in required:
            check_text(name, 128)
        expected = spec.get('expected_text_sha256')
        if expected is not None:
            if not re.fullmatch('[a-f0-9]{64}', expected):
                raise ValueError('expected_text_sha256 must be a lowercase SHA-256 digest')
        match = spec.get('expected_json')
        if match is not None:
            parsed = json.loads(check_text(match), object_pairs_hook=unique_fields)
            if expected or not isinstance(parsed, dict) or not parsed:
                raise ValueError('provide a nonempty JSON object or an exact text digest')
            match = json.dumps(parsed, sort_keys=True, allow_nan=False)
        artifact = spec.get('artifact_name')
        if artifact is not None:
            check_text(artifact, 160)
        requires_check = bool(required or expected or match or artifact) or spec.get('requires_check', False)
        if requires_check and not can_verify:
            raise ValueError('enable a verification tool before requiring checks')
        new_item = dict(id=spec['id'], description=check_text(spec['description']),
            dependencies=spec.get('dependencies', []), requires_check=requires_check, required_tools=required,
            status='pending', evidence=[], note='')
        if spec.get('response_only'):
            if requires_check:
                raise ValueError('response-only items cannot require tool verification')
            new_item['response_only'] = True
        if artifact:
            new_item['artifact_name'] = artifact
        if match:
            new_item['expected_json'] = match
        if expected:
            new_item['expected_text_sha256'] = expected
        existing = next((i for i in previous if i['id'] == spec['id']), None)
        fields = ('description', 'dependencies', 'required_tools', 'requires_check',
                  'response_only', 'expected_text_sha256', 'expected_json', 'artifact_name')
        if existing and all(existing.get(k) == new_item.get(k) for k in fields):
            continue
        state['items'].append(new_item)
    for key in args.get('reviewed_calls', []):
        if key not in state['unknown']:
            raise ValueError('unknown interrupted operation')
        state['unknown'].remove(key)
        state['reviewed_calls'].append(key)
    for key in args.get('questions', []):
        if key not in state['pending_sources']:
            raise ValueError('unknown question')
        state['pending_sources'].remove(key)
        state.setdefault('questions', []).append(key)
    for key in args.get('acknowledge', []):
        if key not in state['pending_sources']:
            raise ValueError('unknown correction')
        state['pending_sources'].remove(key)
