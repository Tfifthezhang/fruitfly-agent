"""Single writer for objective revisions. The canonical Session owns operation facts."""
import json
from copy import deepcopy
from hashlib import sha256
from uuid import uuid4
from fruitfly_agent.core.data_model import message_from_dict
from .contracts import TaskStateStore
from .transitions import CLOSED, check_text, invalidate, move, validate


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def find(state, key):
    for item in state['items']:
        if item['id'] == key:
            return item
    raise ValueError('unknown work item')


class TaskService:
    def __init__(self, store: TaskStateStore, session, settings):
        if store is None or session is None:
            raise ValueError('task management requires a durable host store and Session')
        self.store, self.session, self.settings = store, session, settings
        self.state = store.read() or {'revision': 0}
        self.poisoned = False
        self._offset = 0
        self._users, self._results, self._pending = {}, {}, {}
        self._uncertain = set()
        self.check_available = False
        self.recovered = bool(self.state['revision'])
        if self.recovered:
            validate(self.state, settings)
            self.validate_recovery(())

    def facts(self):
        # Session entries are append-only. Retain only identifiers and digests.
        users, results, pending = self._users, self._results, self._pending
        uncertain = self._uncertain
        internal = {'update_plan', 'get_plan', 'verify_progress', 'record_progress', 'request_user_input'}
        entries = self.session.read_all()
        for entry in entries[self._offset:]:
            if entry.type != 'message':
                continue
            source = f'session:{entry.id}'
            m = message_from_dict(entry.payload['message'])
            if m.role == 'user':
                users[source] = digest(m.to_dict())
            elif m.role == 'assistant':
                pending.update((c.id, c.name) for c in m.tool_calls)
            elif m.role == 'toolResult':
                name = pending.pop(m.tool_call_id, None)
                if m.is_error and 'Do not automatically replay' in m.text:
                    uncertain.add(source)
                if name and name not in internal:
                    results[source] = (m.tool_call_id, m.is_error, digest(m.to_dict()), name)
        self._offset = len(entries)
        return users.copy(), results, uncertain | pending.keys()

    def source_page(self, source, offset):
        if source not in self.state.get('sources', {}):
            raise ValueError('unknown user source')
        entry = self.session.read_all()[int(source.split(':')[1]) - 1]
        message = message_from_dict(entry.payload['message'])
        if message.role != 'user' or digest(message.to_dict()) != self.state['sources'][source]:
            raise ValueError('task user source mismatch')
        content = message.content
        if not isinstance(content, str):
            content = '\n'.join(getattr(b, 'text', '[image attachment]') for b in content)
        end = offset + 4000
        return dict(source=source, text=content[offset:end], next_offset=end if end < len(content) else None)

    def validate_recovery(self, messages):
        if not self.state['revision']:
            return
        users, results, _ = self.facts()
        if any(users.get(k) != v for k, v in self.state['sources'].items()):
            raise ValueError('task user source mismatch')
        for item in self.state['items']:
            for ref in item['evidence']:
                if results.get(ref['source']) != (ref['call'], False, ref['digest'], ref['tool']):
                    raise ValueError('task evidence mismatch')

    def snapshot(self):
        if self.poisoned:
            raise RuntimeError('task commit unconfirmed, reopen the Session')
        state = deepcopy(self.state)
        if self.recovered:
            if any(i['status'] == 'in_progress' for i in state['items']):
                state['status'] = 'review_required'
            for item in state['items']:
                if item['status'] == 'in_progress':
                    item['status'] = 'interrupted'
                    item['note'] = 'Inspect existing effects before resuming.'
        return state

    def history(self, limit=20):
        n = self.state['revision']
        return [self.store.read(i)['event'] for i in range(max(1, n-limit+1), n+1)]

    def begin(self, expected, *, user=False):
        state = self.snapshot()
        if not user and state.get('paused'):
            raise ValueError('plan paused by user')
        if type(expected) is not int or state['revision'] != expected:
            raise ValueError(f"revision conflict, current revision {state['revision']}")
        return state

    def publish(self, state, event, item_id=''):
        validate(state, self.settings)
        expected = state['revision']
        state['revision'] += 1
        state['event'] = dict(kind=event, task_id=state['id'], item_id=item_id,
                              revision=state['revision'], event_id=uuid4().hex)
        statuses = {i['status'] for i in state['items']}
        if state.get('paused'):
            status = 'paused'
        elif state['pending_sources'] or state['unknown']:
            status = 'review_required'
        elif statuses == {'completed'}:
            status = 'completed'
        elif statuses <= CLOSED:
            status = 'cancelled' if 'completed' not in statuses else 'partial'
        elif statuses - CLOSED <= {'blocked', 'waiting_for_user', 'failed', 'interrupted'}:
            status = 'blocked'
        else:
            status = 'active'
        state['status'] = status
        if len(json.dumps(state, ensure_ascii=False)) > 119000:
            raise ValueError('task snapshot too large')
        try:
            self.store.commit(state, expected)
        except Exception:
            self.poisoned = True
            raise
        self.state = state
        self.recovered = False
        return self.snapshot()

    def interrupt(self):
        if any(i['status'] == 'in_progress' for i in self.state.get('items', [])):
            self.recovered = True
            self.reconcile()

    def reconcile(self):
        if not self.state['revision']:
            return
        users, _, pending = self.facts()
        state = self.snapshot()
        new = [k for k in users if k not in state['sources']]
        changed = False
        if new and state['status'] not in ('completed', 'cancelled', 'partial'):
            state['pending_sources'].extend(new)
            state['sources'].update(users)
            changed = True
        if self.recovered or pending:
            unknown = sorted((set(state['unknown']) | set(pending)) - set(state['reviewed_calls']))
            if unknown != state['unknown'] or state != self.state:
                state['unknown'] = unknown
                changed = True
            self.recovered = False
        if changed:
            self.publish(state, 'review_required')

    def plan(self, args):
        state = self.begin(args['expected_revision'])
        users, _, _ = self.facts()
        if not users:
            raise ValueError('a user objective is required')
        create = not state['revision'] or args.get('new_objective')
        if create:
            if state['revision'] and state['status'] not in ('completed', 'cancelled', 'partial'):
                raise ValueError('finish or cancel the previous objective first')
            state = dict(id=uuid4().hex, revision=state['revision'], sources=users,
                         objective=check_text(args.get('objective')), items=[], constraints=[],
                         requirements=[], pending_sources=[], unknown=[], reviewed_calls=[], paused=False)
        elif 'objective' in args:
            raise ValueError('preserve the objective, append updated requirements instead')
        for field in ('constraints', 'requirements'):
            for text in args.get(field, []):
                text = check_text(text)
                if text not in state[field]:
                    state[field].append(text)
                    invalidate(state, [i['id'] for i in state['items']])
        for spec in args.get('items', []):
            required = spec.get('required_tools', [])
            if len(required) > 16 or len(set(required)) != len(required):
                raise ValueError('provide up to 16 distinct required tools')
            for name in required:
                check_text(name, 128)
            requires_check = bool(required) or spec.get('requires_check', False)
            if requires_check and not self.check_available:
                raise ValueError('enable a verification tool before requiring checks')
            state['items'].append(dict(id=spec['id'], description=check_text(spec['description']),
                dependencies=spec.get('dependencies', []), requires_check=requires_check, required_tools=required,
                status='pending', evidence=[], note=''))
        for key in args.get('reviewed_calls', []):
            if key not in state['unknown']:
                raise ValueError('unknown interrupted operation')
            state['unknown'].remove(key)
            state['reviewed_calls'].append(key)
        for key in args.get('acknowledge', []):
            if key not in state['pending_sources']:
                raise ValueError('unknown correction')
            state['pending_sources'].remove(key)
        return self.publish(state, 'plan_created' if create else 'plan_revised')

    def progress(self, args):
        state = self.begin(args['expected_revision'])
        if args['status'] == 'completed' and (state['pending_sources'] or state['unknown']):
            raise ValueError('review outstanding corrections and uncertain effects first')
        item = find(state, args['item_id'])
        _, results, _ = self.facts()
        evidence = []
        for key in args.get('evidence_refs', []):
            matches = [(k, row) for k, row in results.items() if key in (k, row[0])]
            if len(matches) != 1 or matches[0][1][1]:
                raise ValueError('cite an unambiguous successful Session result')
            source, (call, _, identity, name) = matches[0]
            evidence.append(dict(source=source, call=call, digest=identity, tool=name))
        note = check_text(args['note']) if args.get('note') else ''
        move(state, item, args['status'], note, evidence)
        item.pop('request_kind', None)
        if args.get('request_kind'):
            item['request_kind'] = args['request_kind']
        return self.publish(state, 'item_' + args['status'], item['id'])

    def control(self, action, item_id, expected):
        state = self.begin(expected, user=True)
        if action in ('pause', 'continue'):
            if action == 'continue' and state['status'] in ('completed', 'partial', 'cancelled'):
                raise ValueError('reopen a closed item first')
            state['paused'] = action == 'pause'
            for item in state['items']:
                if state['paused'] and item['status'] == 'in_progress':
                    item['status'] = 'interrupted'
        elif action in ('cancel', 'reopen'):
            item = find(state, item_id)
            invalidate(state, [item_id])
            item['status'] = 'cancelled' if action == 'cancel' else 'needs_revision'
        else:
            raise ValueError('unknown task operation')
        return self.publish(state, action, item_id)

    def check(self, args, provider):
        state = self.begin(args['expected_revision'])
        item = find(state, args['item_id'])
        if item['status'] != 'reviewing':
            raise ValueError('submit work for review first')
        self.validate_recovery(())
        receipt = provider(deepcopy(item), tuple(state['requirements']), tuple(state['constraints']))
        item['check'] = receipt
        return self.publish(state, 'verification_updated', item['id'])
