"""The environment owns the other end of a private socket pair."""
from fruitfly_agent.runtime_spec.interaction import receive, send


class InteractionClient:
    def __init__(self, stream):
        self.stream = stream
        self.sequence = 0
        self.pending = None
        self.state = 'new'

    def _request(self, kind, **payload):
        self.sequence += 1
        key = 'input-' + str(self.sequence)
        send(self.stream, kind, key, **payload)
        return key

    def open(self, policy, tools):
        if self.state != 'new':
            raise ValueError('interaction already opened')
        key = self._request('open', policy=policy, tools=tools)
        if receive(self.stream, 'ready')['request_id'] != key:
            raise ValueError('incorrect startup acknowledgement')
        self.state = 'ready'

    def resume(self, messages):
        if self.sequence != 1 or self.state != 'ready':
            raise ValueError('history is only valid at initialization')
        self.turn = self._request('history', messages=messages)
        return self._next()

    def user(self, content):
        if self.state != 'ready':
            raise ValueError('unexpected user message')
        self.turn = self._request('user_message', content=content)
        return self._next()

    def results(self, results):
        if self.state != 'pending' or not self.pending:
            raise ValueError('no pending calls')
        if [item['id'] for item in results] != [c['id'] for c in self.pending['calls']]:
            raise ValueError('tool result identities differ')
        send(self.stream, 'tool_results', self.pending['request_id'], results=results)
        self.pending = None
        return self._next()

    def _next(self):
        self.state = 'waiting'
        row = receive(self.stream, 'assistant_message', 'tool_calls')
        if row['type'] == 'tool_calls':
            self.pending = row
            self.state = 'pending'
        else:
            if row['request_id'] != self.turn:
                raise ValueError('out of order assistant response')
            self.state = 'ready'
        return row

    def close(self):
        if self.state == 'closed':
            return
        key = self._request('cancel' if self.state == 'pending' else 'close')
        if receive(self.stream, 'closed')['request_id'] != key:
            raise ValueError('unconfirmed host shutdown')
        self.state = 'closed'
