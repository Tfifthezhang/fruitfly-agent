"""Native host with scripted Provider, or a deterministic world peer."""
import asyncio
from contextlib import contextmanager
import io
from pathlib import Path
import socket
import sys
from unittest.mock import Mock, patch
from fruitfly_agent.run.interaction_host.session import serve
from fruitfly_eval.backends.worker import main



def host(world):
    from tests.support.faux_provider import FauxProvider
    provider = FauxProvider()
    if world:
        provider.respond_tool_call('appworld_execute', {'code': 'print(1)'})
    else:
        provider.respond_tool_call('lookup', {})
        provider.respond_text('found')
        provider.respond_text('confirmed')
    registry = Mock()
    registry.create.return_value = provider
    with socket.socket(fileno=int(sys.argv[1])) as channel, channel.makefile('rwb') as stream:
        asyncio.run(serve(stream, Path(sys.argv[2]), Path.cwd(), registry))


def probe(payload):
    return {'version': '0.2.0', 'tasks': [{'id': 'one'}, {'id': 'two'}]}


def execute(payload, client, root):
    client.open('visible policy', [dict(name='lookup', description='search', parameters={'type': 'object'})])
    row = client.user('Find a record')
    assert row['calls'][0]['name'] == 'lookup'
    answer = client.results([dict(id=row['calls'][0]['id'], content='found', is_error=False, terminate=False)])
    assert answer['content'] == 'found'
    assert client.user('Confirm')['content'] == 'confirmed'
    (root / 'official').mkdir()
    (root / 'official/private.json').write_text('PROTECTED-GRADER')
    return {'task_id': payload['task_id'], 'reward': int(payload['attempt'] == 1),
            'termination': 'user_stop', 'measurements': {'agent_turns': 3}}


@contextmanager
def fake_container(root, settings, mode, task):
    if mode == 'execute':
        data = b'{"instruction":"count"}\n{"content":"1","completed":true}\n'
    else:
        data = b'{"task_id":"abc_1","reward":1,"tests":{"private":"PROTECTED-GRADER"}}\n'
    process = Mock(stdout=io.BytesIO(data), stdin=io.BytesIO())
    yield process
    if mode == 'execute':
        assert b'print(1)' in process.stdin.getvalue()
        assert b'finish' in process.stdin.getvalue()


def world_probe(payload):
    return {'version': '0.1.3.post1', 'tasks': [{'id': 'abc_1', 'scenario': 'abc'}]}


if __name__ == '__main__':
    sys.path.append(str(Path(__file__).resolve().parents[2]))
    if sys.argv[1] in ('host', 'world-host'):
        host(sys.argv.pop(1) == 'world-host')
    elif sys.argv[1] == 'world':
        sys.argv.pop(1)
        from fruitfly_eval.appworld import environment
        with patch.object(environment, 'launch', fake_container):
            main(world_probe, environment.execute)
    else:
        main(probe, execute)
