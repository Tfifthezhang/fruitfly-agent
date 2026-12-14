"""Runtime permissions behavior and failure contracts."""
from __future__ import annotations
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from fruitfly_agent.core.session import Session
from tests.support.faux_provider import FauxProvider
from tests.support.run import _write_catalog


class RuntimePermissionWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_external_tools_confirm_and_restore_does_not_restore_grants(self):
        from fruitfly_agent.interactive import AgentApplication
        from fruitfly_agent.run import RunApplicationFactory
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            workspace = root / 'workspace'
            workspace.mkdir()
            _write_catalog(workspace / '.fruitfly/models.yaml', {'offline': 'offline-model'})
            provider = FauxProvider()
            registry = Mock()
            registry.create.return_value = provider
            factory = RunApplicationFactory(cwd=workspace, user_root=(workspace) / '.fruitfly-user',
                environment={'TEST_API_KEY': 'offline-placeholder'}, provider_registry=registry)
            factory.configuration.set_mechanism('working-memory-reduction', enabled=False)
            factory.configuration.save()
            factory.reload_configuration()
            app = AgentApplication(factory)
            self.addAsyncCleanup(app.close)
            prompts = []
            async def approve(prompt):
                prompts.append(prompt)
                return 'session'
            app.set_authorization_handler(approve)
            path = workspace / '.fruitfly' / 'sessions' / 'permissions.jsonl'
            await app.start(session_path=path)
            target = root / 'outside.txt'
            provider.respond_tool_call('write', {'path': str(target), 'content': 'first'})
            provider.respond_text('written')
            result = await app.submit('write external file')
            self.assertFalse(result.is_error)
            self.assertEqual('first', target.read_text())
            self.assertEqual(1, len(prompts))
            self.assertEqual(1, app.status.permission_grants)
            provider.respond_tool_call('read', {'path': str(target)})
            provider.respond_text('read')
            await app.submit('read approved directory')
            self.assertEqual(1, len(prompts))
            await app.close()
            await app.start(resume=True, session_path=path)
            self.assertEqual(0, app.status.permission_grants)
            provider.respond_tool_call('write', {'path': str(target), 'content': 'second'})
            provider.respond_text('written again')
            await app.submit('write after restore')
            self.assertEqual(2, len(prompts))
            self.assertEqual('second', target.read_text())
            app.clear_authorizations()
            self.assertEqual(0, app.status.permission_grants)
            await app.close()
            with Session(path) as durable:
                decisions = [e.payload for e in durable.read_all() if e.payload.get('kind') == 'authorization']
                self.assertEqual(3, len(decisions))
                self.assertTrue(all(e['allowed'] for e in decisions))
                self.assertTrue(all('arguments' not in e and 'command' not in e for e in decisions))

    async def test_guarded_checkpoint_tools_survive_resume(self):
        import json
        from fruitfly_agent.interactive import AgentApplication
        from fruitfly_agent.run import RunApplicationFactory
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        _write_catalog(root / '.fruitfly/models.yaml', {'offline': 'offline-model'})
        provider = FauxProvider()
        registry = Mock()
        registry.create.return_value = provider
        factory = RunApplicationFactory(cwd=root, user_root=root / '.fruitfly-user',
            environment={'TEST_API_KEY': 'offline-placeholder'}, provider_registry=registry)
        factory.configuration.set_mechanism('work-products', enabled=True)
        factory.configuration.save()
        factory.reload_configuration()
        app = AgentApplication(factory)
        self.addAsyncCleanup(app.close)
        path = root / 'guarded.jsonl'
        await app.start(session_path=path)
        provider.respond_tool_call('save_checkpoint', dict(name='plan', expected_revision=0, content='{"n":1}'))
        provider.respond_tool_call('list_work_products', {})
        provider.respond_tool_call('patch_checkpoint', dict(name='plan', expected_revision=1,
            changes=[dict(path=['n'], operation='replace', value='2')]))
        provider.respond_text('Saved')
        await app.submit('Save and revise progress')
        for call in provider.calls[1:]:
            result = call['messages'][-1]
            self.assertFalse(result.is_error, result.text)
        self.assertEqual(4, len(provider.calls))
        self.assertIn('list_work_products', provider.calls[1]['tools'])
        await app.close()
        await app.start(resume=True, session_path=path)
        provider.respond_tool_call('read_work_product', dict(producer='parent', name='plan', revision=2))
        provider.respond_text('Read')
        await app.submit('Read saved progress')
        result = provider.calls[-1]['messages'][-1]
        self.assertEqual({'n': 2}, json.loads(json.loads(result.text)['text']))
        await app.close()
        with Session(path) as session:
            decisions = [e.payload for e in session.read_all() if e.payload.get('kind') == 'authorization']
            self.assertEqual(['work_product_write', 'work_product_read'] * 2,
                             [d['operation'] for d in decisions])
            self.assertTrue(all(d['allowed'] for d in decisions))
