"""Incremental, session-local execution facts."""
import json
from hashlib import sha256
from fruitfly_agent.core.data_model import message_from_dict


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class SessionIndex:
    def __init__(self, session, resources):
        self.session = session
        self.resources = resources
        self.excluded = set()
        self._offset = 0
        self._users, self._results, self._pending = {}, {}, {}
        self._uncertain = set()

    def recent(self, limit):
        rows = self.facts()[1]
        return [dict(source=k, tool=row[3]) for k, row in rows.items() if not row[1]][-limit:]

    def observed(self, after, limit):
        rows = [dict(source=k, tool=row[3]) for k, row in self.facts()[1].items()
                if not row[1] and int(k.split(':')[1]) > after]
        return len(rows), rows[-limit:][::-1]

    def resolve(self, key):
        if key.startswith('resource://'):
            if self.resources is None:
                raise ValueError('no mounted sources')
            key = self.resources.source(key)
        matches = [(k, row) for k, row in self.facts()[1].items() if key in (k, row[0])]
        if len(matches) != 1 or matches[0][1][1]:
            raise ValueError('cite an unambiguous successful Session result')
        source, (call, _, identity, name) = matches[0]
        return dict(source=source, call=call, digest=identity, tool=name)

    def facts(self):
        # Session entries are append-only. Retain only identifiers and digests.
        users, results, pending = self._users, self._results, self._pending
        uncertain = self._uncertain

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
                if name and name not in self.excluded:
                    results[source] = (m.tool_call_id, m.is_error, digest(m.to_dict()), name)
        self._offset = len(entries)
        eligible = {key: row for key, row in results.items() if row[3] not in self.excluded}
        return users.copy(), eligible, uncertain | pending.keys()

    def message(self, record):
        ref = record['source']
        if self.resolve(ref) != record:
            raise ValueError('evidence changed')
        entry = self.session.read_all()[int(ref.split(':')[1]) - 1]
        message = message_from_dict(entry.payload['message'])
        return message

    def text(self, record):
        return self.message(record).text

    def response(self, entry):
        if entry.type != 'message':
            return None
        message = message_from_dict(entry.payload['message'])
        if (message.role == 'assistant' and message.stop_reason == 'stop'
                and not message.tool_calls and message.text.strip()):
            return dict(source=f'session:{entry.id}', digest=digest(message.to_dict()))
        return None

    def validate_response(self, reference):
        index = int(reference['source'].split(':')[1]) - 1
        if self.response(self.session.read_all()[index]) != reference:
            raise ValueError('response evidence mismatch')
