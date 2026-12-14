"""Validate transitions independently of the planning method."""
import re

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


def check_text(value, size=1200):
    if not isinstance(value, str) or not value.strip() or len(value) > size or '\x00' in value:
        raise ValueError('invalid or oversized task text')
    return value.strip()


def validate(state, settings):
    items = state['items']
    if not 1 <= len(items) <= settings['max_work_items']:
        raise ValueError('work item limit exceeded')
    if sum(bool(i.get('response_only')) for i in items) > 1:
        raise ValueError('only one final response is allowed')
    graph = {}
    for item in items:
        key = item['id']
        if not re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,47}', key) or key in graph:
            raise ValueError('invalid or duplicate item ID')
        check_text(item['description'])
        deps = item['dependencies']
        if len(deps) > settings['max_dependencies'] or len(set(deps)) != len(deps):
            raise ValueError('invalid dependencies')
        if item['status'] not in OPEN | CLOSED:
            raise ValueError('unknown work status')
        graph[key] = set(deps)
    response_ids = {item['id'] for item in items if item.get('response_only')}
    if any(deps & response_ids for deps in graph.values()):
        raise ValueError('a final response cannot be a prerequisite')
    while graph:
        ready = {k for k, v in graph.items() if not v}
        if not ready:
            raise ValueError('missing dependency or cycle')
        graph = {k: v - ready for k, v in graph.items() if k not in ready}
    for field in ('constraints', 'requirements'):
        if len(state[field]) > 64:
            raise ValueError('too many requirements')
        for text in state[field]:
            check_text(text)
    check_text(state['objective'])


def invalidate(state, roots):
    affected = set(roots)
    while True:
        more = {i['id'] for i in state['items'] if affected.intersection(i['dependencies'])} - affected
        if not more:
            break
        affected.update(more)
    for item in state['items']:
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
        raise ValueError('invalid work item transition')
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
            raise ValueError('completion requires successful evidence')
        if item['requires_check'] and item.get('check', {}).get('status') != 'passed':
            raise ValueError('an independent check is required')
    item.update(status=target, note=note)


def find(state, key):
    for item in state['items']:
        if item['id'] == key:
            return item
    raise ValueError('unknown work item')
