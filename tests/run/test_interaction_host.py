"""Native loop, validation, batching and history without provider access."""
import asyncio
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest

from fruitfly_agent.core.data_model import AssistantMessage, ToolCallBlock
from fruitfly_agent.core.session.storage import Session
from fruitfly_agent.lab.catalog import builtin_catalog, materialize_system
from fruitfly_agent.run.configuration import HarnessProfile
from fruitfly_agent.run.interaction_host.session import serve
from fruitfly_agent.runtime_spec.interaction import receive, send
from tests.support.assembly import AssemblyWorkspace
from tests.support.faux_provider import FauxProvider


class HostTests(unittest.TestCase):
    def test_native_batch_and_history(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        workspace = AssemblyWorkspace(root)
        provider = FauxProvider()
        workspace.registry.create.side_effect = lambda *_: provider
        profile = HarnessProfile('default', str(workspace.model_path), 'offline',
                                 tuple(builtin_catalog().default_selections()))
        materialize_system(profile, root / 'bundle/config.yaml', model_source=workspace.model_path)
        provider.respond(AssistantMessage(content=[ToolCallBlock(id=k, name=n, input={})
            for k, n in [('a', 'query'), ('bad', 'bash'), ('b', 'query')]], stop_reason='toolUse'))
        provider.respond_text('confirmed')
        provider.respond_text('done')
        left, right = socket.socketpair()
        with left, right, left.makefile('rwb') as host, right.makefile('rwb') as peer:
            left.settimeout(4)
            send(peer, 'open', 'open', policy='Follow domain policy', tools=[
                {'name': 'query', 'description': 'query', 'parameters': {'type': 'object'}}])
            send(peer, 'user_message', '1', content='first')
            send(peer, 'tool_results', 'batch-1', results=[
                dict(id=k, content=k, is_error=False, terminate=False) for k in ('a', 'b')])
            send(peer, 'user_message', '2', content='next')
            send(peer, 'close', '3')
            asyncio.run(serve(host, root / 'bundle', root, workspace.registry))
            receive(peer, 'ready')
            self.assertEqual([c['id'] for c in receive(peer, 'tool_calls')['calls']], ['a', 'b'])
            self.assertEqual(receive(peer, 'assistant_message')['content'], 'confirmed')
            self.assertEqual(receive(peer, 'assistant_message')['content'], 'done')
            receive(peer, 'closed')
        history = Session.inspect(root / 'session.jsonl').messages()
        self.assertEqual([m.content for m in history if m.role == 'user'], ['first', 'next'])
        self.assertEqual(json.loads((root / 'model-usage.json').read_text())['used'], 3)

    def test_cancel_pending_batch_closes_native_owner(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        workspace = AssemblyWorkspace(root)
        provider = FauxProvider()
        workspace.registry.create.side_effect = lambda *_: provider
        profile = HarnessProfile('default', str(workspace.model_path), 'offline',
                                 tuple(builtin_catalog().default_selections()))
        materialize_system(profile, root / 'bundle/config.yaml', model_source=workspace.model_path)
        provider.respond_tool_call('query', {})
        left, right = socket.socketpair()
        with left, right, left.makefile('rwb') as host, right.makefile('rwb') as peer:
            left.settimeout(4)
            send(peer, 'open', 'open', policy='Follow domain policy', tools=[
                {'name': 'query', 'description': 'query', 'parameters': {'type': 'object'}}])
            send(peer, 'user_message', '1', content='first')
            send(peer, 'cancel', '2')
            asyncio.run(serve(host, root / 'bundle', root, workspace.registry))
            receive(peer, 'ready')
            receive(peer, 'tool_calls')
            self.assertEqual(receive(peer, 'closed')['request_id'], '2')
        last = Session.inspect(root / 'session.jsonl').messages()[-1]
        self.assertTrue(last.is_error)
        self.assertEqual(last.tool_call_id, 'call_1')

    def test_malformed_frame(self):
        for line in (b'{}\n', b'{"type":"close","request_id":"1","request_id":"1"}\n', b'no newline'):
            with self.assertRaises(ValueError):
                receive(io.BytesIO(line), 'close')
