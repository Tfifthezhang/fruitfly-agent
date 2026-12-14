"""Revisioned task snapshots with a separate, host-only locator namespace."""
import json
from .work_products import WorkProductStore


class TaskStateStore:
    def __init__(self, root, artifacts, session):
        self.session = session
        self.root = root
        self.store = WorkProductStore(root, artifacts, producer='state', read_all=False)

    def read(self, revision=None):
        if self.root.is_symlink():
            raise ValueError('invalid task state root')
        rows = self.store.entries()
        if revision is None:
            anchor = next((e.payload for e in reversed(self.session.read_all())
                           if e.type == 'meta' and e.payload.get('kind') == 'taskRevision'), None)
            if anchor:
                if not rows or rows[0]['revision'] < anchor['revision']:
                    raise ValueError('task state missing or rolled back')
                if rows[0]['revision'] == anchor['revision'] and rows[0]['artifact_id'] != anchor['artifact_id']:
                    raise ValueError('task revision does not match the Session')
                if rows[0]['revision'] > anchor['revision']:
                    previous = self.read(anchor['revision'])
                    if previous['event']['event_id'] != anchor['event_id']:
                        raise ValueError('task history diverged from the Session')
        if not rows:
            if revision is not None or (self.root / 'state').exists():
                raise ValueError('task state locator missing')
            return None
        if len(rows) != 1 or rows[0]['name'] != 'current':
            raise ValueError('invalid task state directory')
        if revision is None:
            revision = rows[0]['revision']
        state = json.loads(self.store.read('state', 'current', revision))
        if not isinstance(state, dict) or state.get('revision') != revision:
            raise ValueError('task revision mismatch')
        return state

    def commit(self, state, expected):
        if state['revision'] != expected + 1:
            raise ValueError('invalid task revision')
        receipt = self.store.save('current', json.dumps(state, ensure_ascii=False, allow_nan=False,
            separators=(',', ':')), expected)
        self.session.append('meta', dict(kind='taskRevision', revision=receipt['revision'],
            artifact_id=receipt['artifact_id'], event_id=state['event']['event_id']), sync=True)
