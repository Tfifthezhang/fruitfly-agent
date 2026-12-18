"""Single writer for objective revisions. The canonical Session owns operation facts."""
import json
from copy import deepcopy
from ..evidence import SessionIndex, digest
from uuid import uuid4
from fruitfly_agent.core.data_model import message_from_dict
from .contracts import TaskStateStore
from .reconciliation import reconcile_inputs
from .planning import apply_changes, scope_action
from .transitions import find, CLOSED, check_text, invalidate, move, validate, TaskValidationError


class TaskService:
    def __init__(self, store: TaskStateStore, session, settings, resources=None):
        if store is None or session is None:
            raise ValueError('task management requires a durable host store and Session')
        self.store, self.session, self.settings = store, session, settings
        self.state = store.read() or {'revision': 0}
        self.poisoned = False
        self.index = SessionIndex(session, resources)
        self.facts = self.index.facts
        self.verifier = None
        self.request_revision = None
        self.recovered = bool(self.state['revision'])
        if self.recovered:
            validate(self.state, settings)
            self.validate_recovery(())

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
            if item.get('response'):
                self.index.validate_response(item['response'])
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

    def bind_revision(self, args):
        # Only the request hook and successful writes within this batch may advance this cursor.
        if self.request_revision is None:
            return args
        if args.get('expected_revision', self.request_revision) != self.request_revision:
            raise ValueError('revision conflict with request snapshot')
        return dict(args, expected_revision=self.request_revision)

    def advance_revision(self, view):
        if self.request_revision is not None:
            self.request_revision = view['revision']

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
        changed = reconcile_inputs(state, self.state, users, pending, self.recovered)
        self.recovered = False
        if self.verifier and not state.get('paused'):
            for item in state['items']:
                if item.get('artifact_name') and item['status'] == 'completed':
                    fresh = self.verifier(deepcopy(item), tuple(state['requirements']), tuple(state['constraints']))
                    if fresh['status'] != 'passed' or fresh.get('artifact') != item['check'].get('artifact'):
                        invalidate(state, [item['id']])
                        changed = True
        if changed:
            self.publish(state, 'review_required')

    def plan(self, args):
        state = self.begin(args.get('expected_revision', 0))
        users, _, _ = self.facts()
        if not users:
            raise ValueError('a user objective is required')
        scope = scope_action(state, args)
        create = not state['revision'] or args.get('new_objective')
        if create:
            if state['revision'] and state['status'] not in ('completed', 'cancelled', 'partial'):
                raise ValueError('finish or cancel the previous objective first')
            missing = [k for k in ('objective', 'items') if not args.get(k)]
            if missing:
                raise TaskValidationError('missing_' + missing[0], missing[0],
                    'Creating a plan requires an objective and at least one item.',
                    'Submit objective and items with id and description.', missing_fields=missing)
            state = dict(id=uuid4().hex, progress_after=len(self.session.read_all()), revision=state['revision'], sources=users,
                         objective=check_text(args['objective'], field='objective'), items=[], constraints=[],
                         requirements=[], pending_sources=[], unknown=[], reviewed_calls=[], paused=False)
        elif 'objective' in args and args['objective'].strip() != state['objective']:
            raise ValueError('preserve the objective, append updated requirements instead')
        apply_changes(state, args, [] if create else self.state['items'], self.verifier is not None, scope)
        if state == self.state:
            return self.snapshot()
        return self.publish(state, 'plan_created' if create else 'plan_revised')

    def progress(self, args):
        state = self.begin(args['expected_revision'])
        if args['status'] == 'completed' and (state['pending_sources'] or state['unknown']):
            pending = state['pending_sources']
            hints = []
            if pending:
                hints.append('Inspect pending_sources with get_plan and classify via update_plan.message_actions.')
            if state['unknown']:
                hints.append('Inspect effects and submit only checked unknown IDs in update_plan.reviewed_calls.')
            raise TaskValidationError('pending_user_messages' if pending else 'unreviewed_operations',
                                      'status', 'Completion requires review.', ' '.join(hints))
        item = find(state, args['item_id'])
        if item.get('response_only') and args['status'] == 'in_progress' and any(
                other['id'] != item['id'] and other['status'] not in CLOSED for other in state['items']):
            raise ValueError('finish other work before the final response')
        if item.get('response_only') and (args.get('evidence_refs') or args['status'] in ('completed', 'reviewing')):
            raise ValueError('a response item closes on a committed final answer')
        evidence = [self.index.resolve(k) for k in args.get('evidence_refs', [])]
        note = check_text(args['note']) if args.get('note') else ''
        if args['status'] == 'completed' and item['requires_check'] and (
                item.get('artifact_name') or item.get('check', {}).get('status') != 'passed' or evidence and evidence != item['evidence']):
            if not self.verifier:
                raise ValueError('verification unavailable')
            move(state, item, 'reviewing', note, evidence)
            self._verify(state, item)
            if item['check']['status'] != 'passed':
                return self.publish(state, 'verification_updated', item['id'])
        position = len(self.session.read_all())
        if args['status'] == 'in_progress' and (
                item['status'] not in ('interrupted', 'in_progress') or 'started_after' not in item):
            item['started_after'] = position
        move(state, item, args['status'], note, evidence)
        state['progress_after'] = position
        item.pop('request_kind', None)
        if args.get('request_kind'):
            item['request_kind'] = args['request_kind']
            if args['request_kind'] == 'review':
                item['acceptance'] = 'pending'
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
        elif action == 'accept':
            item = find(state, item_id)
            if item['status'] != 'completed' or state['pending_sources'] or state['unknown']:
                raise ValueError('resolve outstanding work before acceptance')
            item['acceptance'] = 'accepted'
        elif action in ('cancel', 'reopen'):
            item = find(state, item_id)
            invalidate(state, [item_id])
            if action == 'reopen':
                item['acceptance'] = 'revision_requested'
            item['status'] = 'cancelled' if action == 'cancel' else 'needs_revision'
        else:
            raise ValueError('unknown task operation')
        return self.publish(state, action, item_id)

    def bind(self, verifier):
        if self.verifier is not None:
            raise ValueError('duplicate verification capability')
        self.verifier = verifier

    def _verify(self, state, item):
        self.validate_recovery(())
        prior = item.get('check', {})
        item['check'] = self.verifier(deepcopy(item), tuple(state['requirements']), tuple(state['constraints']))
        if prior.get('status') != 'stale' and 'quality' in prior:
            item['check']['quality'] = prior['quality']

    def review_input(self, args, include_images=False):
        state = self.begin(args['expected_revision'])
        item = find(state, args['item_id'])
        if item['status'] != 'reviewing':
            raise ValueError('submit work for review first')
        self.validate_recovery(())
        results = {}
        images = []
        for record in item['evidence']:
            message = self.index.message(record)
            results[record['source']] = message.text
            if include_images:
                images.extend((record['source'], block.to_dict()) for block in message.content
                              if block.type == 'image')
        return dict(objective=state['objective'], requirements=state['requirements'],
                    constraints=state['constraints'], item=item['description'],
                    results=results, images=images)

    def check(self, args, quality=None):
        state = self.begin(args['expected_revision'])
        item = find(state, args['item_id'])
        if item['status'] != 'reviewing':
            raise ValueError('submit work for review first')
        self._verify(state, item)
        if quality is not None:
            item['check']['quality'] = quality
        return self.publish(state, 'verification_updated', item['id'])

    def finish_response(self):
        if self.state.get('status') != 'active':
            return
        state = self.snapshot()
        active = [i for i in state['items'] if i['status'] not in CLOSED]
        if len(active) != 1 or not active[0].get('response_only') or active[0]['status'] != 'in_progress':
            return
        last = next((e for e in reversed(self.session.read_all()) if e.type == 'message'), None)
        if last and (record := self.index.response(last)):
            item = active[0]
            item.update(response=record, status='completed')
            self.publish(state, 'response_recorded', item['id'])

    def record_audit(self, report):
        state = self.snapshot()
        if state.get('paused'):
            return
        if not (report['unsupported_claims'] or report['unbound_sources']) and 'last_report' not in state:
            return
        if report == state.get('last_report'):
            return
        state['last_report'] = report
        self.publish(state, 'report_reviewed')
