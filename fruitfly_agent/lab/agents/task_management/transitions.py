"""Validate transitions independently of the planning method."""
import re

ITEM_ID = r'[A-Za-z][A-Za-z0-9_-]{0,47}'
ID_RULE = (f'Unique ID matching {ITEM_ID}. Start with an ASCII letter, then use letters, '
           'digits, underscores or hyphens. Maximum 48 characters. Examples: t1, t2.')


class TaskValidationError(ValueError):
    def __init__(self, code, field, message, hint, **details):
        super().__init__(message)
        self.detail = dict(code=code, field=field, error=message, hint=hint, **details)


def check_id(key, field, seen):
    if not isinstance(key, str) or not re.fullmatch(ITEM_ID, key):
        raise TaskValidationError('invalid_item_id', field, 'Invalid item ID.',
            ID_RULE + ' Update dependency references to match.')
    if key in seen:
        raise TaskValidationError('duplicate_item', field, f'Item ID {key!r} is already used in {seen[key]}.',
                                  'Choose a unique ID for the new item.')


CLOSED = {'completed', 'cancelled', 'superseded'}
OPEN = {'pending', 'in_progress', 'reviewing', 'needs_revision', 'blocked',
        'waiting_for_user', 'interrupted', 'failed'}
MOVES = {
    'pending': {'in_progress', 'blocked', 'waiting_for_user'},
    'in_progress': {'reviewing', 'blocked', 'waiting_for_user', 'failed', 'completed'},
    'reviewing': {'completed', 'needs_revision', 'blocked', 'waiting_for_user'},
    'blocked': {'in_progress', 'waiting_for_user'},
    'waiting_for_user': {'in_progress', 'blocked'},
    'needs_revision': {'in_progress', 'blocked'},
    'interrupted': {'in_progress', 'blocked'},
    'failed': {'in_progress', 'blocked'},
    'completed': {'needs_revision'},
}


def check_text(value, size=1200, field="text"):
    if not isinstance(value, str) or not value.strip() or len(value) > size or '\x00' in value:
        raise TaskValidationError('invalid_task_text', field, 'Invalid task text.',
                                  f'Provide nonblank text up to {size} characters without NUL.')
    return value.strip()


def validate(state, settings):
    items = state['items']
    if not 1 <= len(items) <= settings['max_work_items']:
        raise TaskValidationError('item_limit_exceeded', 'items', 'Work item limit exceeded.',
                                  f"Use 1 to {settings['max_work_items']} items in total.")
    if sum(bool(i.get('response_only')) for i in items) > 1:
        raise ValueError('only one final response is allowed')
    graph = {}
    locations = {}
    for index, item in enumerate(items):
        key = item['id']
        check_id(key, f'items[{index}].id', locations)
        locations[key] = f'items[{index}]'
        check_text(item['description'])
        deps = item['dependencies']
        if len(deps) > settings['max_dependencies']:
            raise TaskValidationError('dependency_limit_exceeded', f'{key}.dependencies',
                'Too many dependencies.', f"Use at most {settings['max_dependencies']} prerequisites.")
        if len(set(deps)) != len(deps):
            duplicate = next(d for n, d in enumerate(deps) if d in deps[:n])
            raise TaskValidationError('duplicate_dependency', f'{key}.dependencies',
                f'Repeated prerequisite {str(duplicate)[:48]!r}.', 'List each prerequisite once.')
        if item['status'] not in OPEN | CLOSED:
            raise ValueError('unknown work status')
        graph[key] = set(deps)
    for key, deps in graph.items():
        if not deps <= graph.keys():
            missing = min(str(d)[:48] for d in deps - graph.keys())
            raise TaskValidationError('unknown_dependency', f'{key}.dependencies',
                f'Unknown prerequisite {missing!r}.', 'Reference an existing or newly supplied item ID.')
    response_ids = {item['id'] for item in items if item.get('response_only')}
    if any(deps & response_ids for deps in graph.values()):
        raise ValueError('a final response cannot be a prerequisite')
    while graph:
        ready = {k for k, v in graph.items() if not v}
        if not ready:
            path = []
            key = next(iter(graph))
            while key not in path:
                path.append(key)
                key = min(graph[key])
            raise TaskValidationError('dependency_cycle', f'{key}.dependencies',
                f'Cycle involving {key!r}.', 'Remove a circular prerequisite.',
                cycle=path[path.index(key):][:16])
        graph = {k: v - ready for k, v in graph.items() if k not in ready}
    for field in ('constraints', 'requirements'):
        if len(state[field]) > 64:
            raise ValueError('too many requirements')
        for text in state[field]:
            check_text(text)
    check_text(state['objective'])


def invalidate(state, roots, *, preserve_history=False):
    affected = set(roots)
    while True:
        more = {i['id'] for i in state['items'] if affected.intersection(i['dependencies'])} - affected
        if not more:
            break
        affected.update(more)
    for item in state['items']:
        if preserve_history and item['status'] in ('cancelled', 'superseded'):
            continue
        if item['id'] in affected:
            if item.get('check'):
                item['check']['status'] = 'stale'
            if item['status'] not in ('pending', 'cancelled', 'superseded'):
                item['status'] = 'needs_revision'
            item.pop('response', None)
            item.pop('acceptance', None)
            item['evidence'] = []


def move(state, item, target, note, evidence):
    if item['status'] in CLOSED and target == item['status']:
        raise ValueError('reopen closed work before editing')
    if target not in MOVES.get(item['status'], set()) and target != item['status']:
        raise TaskValidationError('invalid_transition', 'status', 'Invalid work item transition.',
            'Inspect effects and start with in_progress before completion.' if item['status'] in
            ('pending', 'interrupted', 'needs_revision', 'failed', 'blocked', 'waiting_for_user')
            else 'Inspect get_plan and choose a permitted transition.')
    if target in ('in_progress', 'reviewing', 'completed'):
        done = {i['id'] for i in state['items'] if i['status'] == 'completed'}
        if set(item['dependencies']) - done:
            raise ValueError('unmet dependency')
    if target in ('blocked', 'waiting_for_user', 'failed') and not note:
        raise ValueError('explain the blocker')
    if target == 'needs_revision':
        invalidate(state, [item['id']])
    if evidence and item['evidence'] != evidence:
        if item.get('check'):
            item['check']['status'] = 'stale'
        item['evidence'] = evidence
    if target == 'completed':
        if not item['evidence']:
            raise TaskValidationError('missing_evidence', 'evidence_refs', 'Completion requires successful evidence.',
                                      'Cite relevant successful Session results in evidence_refs.')
        if item['requires_check'] and item.get('check', {}).get('status') != 'passed':
            raise ValueError('an independent check is required')
    item.update(status=target, note=note)


def find(state, key):
    for item in state['items']:
        if item['id'] == key:
            return item
    raise ValueError('unknown work item')


def scope_error(field, reason):
    return TaskValidationError('invalid_scope_change', field, reason,
        'Inspect get_plan. Withdraw one open, unprotected item with a separate constraint update.')


def replacement_edges(state, action, field):
    key = action['cancel_item']
    try:
        target = find(state, key)
    except ValueError as error:
        raise scope_error(field + '.cancel_item', 'No matching item.') from error
    if (target['status'] not in OPEN - {'reviewing', 'waiting_for_user'}
            or target.get('response_only') or target['requires_check']):
        raise scope_error(field + '.cancel_item', 'Closed or protected item.')
    edges = {}
    location = field + '.keep_dependents'
    for item in state['items']:
        if key not in item['dependencies'] or item['status'] in ('cancelled', 'superseded'):
            continue
        if item['status'] not in ('pending', 'needs_revision'):
            raise scope_error(location, f"Cannot redirect {item['id']} in {item['status']}.")
        deps = list(dict.fromkeys(dep for old in item['dependencies']
                                  for dep in (target['dependencies'] if old == key else [old])))
        if any(find(state, dep)['status'] in CLOSED - {'completed'} for dep in deps):
            raise scope_error(location, 'Replacement would retain an unavailable prerequisite.')
        edges[item['id']] = deps
    kept = action.get('keep_dependents', [])
    if len(kept) != len(edges) or set(kept) != edges.keys():
        raise TaskValidationError('dependent_review_required', location, 'Direct dependents differ.',
            'Inspect get_plan and list all open direct dependents once if still needed.',
            expected_dependents=list(edges))
    return target, edges
