"""Exercise both registered reducers through the ordinary interactive frontend events."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from fruitfly_agent.interactive import AgentApplication, TerminalRenderer
from fruitfly_agent.interactive.contracts.events import CompactionStarted
from fruitfly_agent.run.application import RunApplicationFactory
from tests.support.faux_provider import FauxProvider
from tests.support.run import _write_catalog


class CompactionRenderingTests(unittest.IsolatedAsyncioTestCase):
    async def test_registered_reducers_publish_the_same_renderable_commit_event(self):
        for mechanism, event_id in (('layered-compaction', 'layered-compaction'),
                                    ('working-memory-reduction', 'working-memory')):
            with self.subTest(mechanism=mechanism), tempfile.TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                _write_catalog(root / '.fruitfly/models.yaml', {'offline': 'offline-model'})
                provider = FauxProvider()
                auxiliary = FauxProvider()
                for _ in range(24):
                    auxiliary.respond_text('Preserved verified evidence and task constraints.')
                registry = Mock()
                registry.create.side_effect = lambda *args, **kwargs: (
                    provider if registry.create.call_count == 1 else auxiliary)
                factory = RunApplicationFactory(cwd=root, user_root=root / 'state', environment={},
                    provider_registry=registry, retained_state_enabled=False)
                for candidate in ('layered-compaction', 'working-memory-reduction'):
                    factory.configuration.set_mechanism(candidate, enabled=candidate == mechanism)
                factory.configuration.set_parameter('context-budget', 'trigger_ratio', '.38')
                factory.configuration.set_parameter('context-budget', 'target_ratio', '.28')
                factory.configuration.save()
                factory.reload_configuration()
                output = io.StringIO()
                renderer = TerminalRenderer(output)
                events = []

                async def receive(event):
                    if isinstance(event, CompactionStarted) and event.outcome == 'applied':
                        events.append(event)
                    await renderer.render(event)

                app = AgentApplication(factory)
                app.set_event_sink(receive)
                try:
                    await app.start()
                    for turn in range(8):
                        provider.respond_text('Historical troubleshooting observation. ' * 90)
                        await app.submit(f'Task step {turn}.')
                    for _ in range(12):
                        provider.respond_text('Preserved verified evidence and task constraints.')
                    await app.submit('Finish from the retained evidence.')
                    self.assertTrue(events, output.getvalue()[-2000:])
                    self.assertTrue(any(event.mechanism_id == event_id for event in events),
                                    [event.mechanism_id for event in events])
                    self.assertIn('[compaction ' + event_id, output.getvalue())
                finally:
                    await app.close()
                    await renderer.close()
