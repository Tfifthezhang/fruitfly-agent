"""Apply changes to an unpublished plan copy."""
import re
import json
from .transitions import check_text, invalidate, find, check_id, TaskValidationError, scope_error, replacement_edges


def unique_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError('duplicate expected JSON field')
    return value


def scope_action(state, args):
    selected = None
    actions = args.get('message_actions', [])
    for index, action in enumerate(actions):
        if 'cancel_item' not in action and 'keep_dependents' not in action:
            continue
        field = f'message_actions[{index}]'
        if action['kind'] != 'constraint':
            raise scope_error(field + '.kind', 'Cancellation requires a constraint.')
        if 'cancel_item' not in action or selected:
            raise scope_error(field + '.cancel_item', 'Only one constraint may cancel an item.')
        if not action.get('text', '').strip():
            raise scope_error(field + '.text', 'Describe the explicit scope reduction.')
        selected = action, field
    if not selected:
        return None
    action, field = selected
    if not state['revision']:
        raise scope_error(field + '.cancel_item', 'Create a plan first.')
    for key in args:
        if key not in ('message_actions', 'affected_items', 'expected_revision'):
            raise scope_error(key, 'Submit other changes separately.')
    if args.get('affected_items') != [action['cancel_item']]:
        raise scope_error('affected_items', 'Supply only the cancelled ID in affected_items.')
    for index, other in enumerate(actions):
        if other is not action and other['kind'] not in ('confirmation', 'question'):
            raise scope_error(f'message_actions[{index}].kind', 'Separate other changes.')
    if state['unknown']:
        raise TaskValidationError('unreviewed_operations', 'unknown', 'Uncertain effects remain.',
                                  'Inspect effects and submit reviewed_calls separately first.')
    return selected


def apply_changes(state, args, previous, can_verify, scope):
    args = dict(args)
    seen_sources = set()

    def require_source(source, field):
        if source not in state['pending_sources'] or source in seen_sources:
            raise TaskValidationError('unknown_user_source', field, 'Nonpending or repeated user source.',
                'Read get_plan and classify each pending_sources ID once.')
        seen_sources.add(source)

    for index, action in enumerate(args.get('message_actions', [])):
        source, kind = action['source'], action['kind']
        require_source(source, f'message_actions[{index}].source')
        state.setdefault('message_kinds', {})[source] = kind
        if kind in ('uncertain', 'new_objective'):
            continue
        if kind in ('feedback', 'requirement', 'correction', 'constraint'):
            field = 'constraints' if kind == 'constraint' else 'requirements'
            args[field] = [*args.get(field, []), check_text(action.get('text'), field=f'message_actions[{index}].text')]
        state['pending_sources'].remove(source)
        if kind == 'question':
            state.setdefault('questions', []).append(source)
    affected = args.get('affected_items', [])
    if scope:
        action, field = scope
        target, edges = replacement_edges(state, action, field)
        text, = args['constraints']
        if text not in state['constraints']:
            state['constraints'].append(text)
        invalidate(state, affected, preserve_history=True)
        target.update(status='cancelled', note=f"Withdrawn by {action['source']}: {text[:160]}")
        for key, deps in edges.items():
            find(state, key)['dependencies'] = deps
        return
    for key in affected:
        find(state, key)
    for field in ('constraints', 'requirements'):
        for text in args.get(field, []):
            text = check_text(text)
            if text not in state[field]:
                state[field].append(text)
                invalidate(state, affected or [i['id'] for i in state['items']])
    seen = {i['id']: 'existing plan' for i in previous}
    for index, spec in enumerate(args.get('items', [])):
        field = f'items[{index}]'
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
        new_item = dict(id=spec['id'], description=check_text(spec['description'], field=field + '.description'),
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
        check_id(spec['id'], field + '.id', seen)
        seen[spec['id']] = field
        state['items'].append(new_item)
    for index, key in enumerate(args.get('reviewed_calls', [])):
        if key not in state['unknown']:
            raise TaskValidationError('invalid_reviewed_call', f'reviewed_calls[{index}]',
                'Unknown or repeated operation.',
                'Review effects and list each ID from unknown once.' if state['unknown'] or index
                else 'Omit reviewed_calls because unknown is empty.')
        state['unknown'].remove(key)
        state['reviewed_calls'].append(key)
    for index, key in enumerate(args.get('questions', [])):
        require_source(key, f'questions[{index}]')
        state['pending_sources'].remove(key)
        state.setdefault('questions', []).append(key)
    for index, key in enumerate(args.get('acknowledge', [])):
        require_source(key, f'acknowledge[{index}]')
        state['pending_sources'].remove(key)
