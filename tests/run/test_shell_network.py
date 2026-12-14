"""Exercise local process routing without opening sockets."""
import tempfile
import unittest
from pathlib import Path

from fruitfly_agent.core.tool_runtime import ToolCallContext
from fruitfly_agent.lab.environment import LocalEnv
from fruitfly_agent.lab.tools import create_bash_tool
from fruitfly_agent.lab.tools.commands import CommandManager
from fruitfly_agent.network.policy import Route
from fruitfly_agent.run.runtime.network import process_route


class ShellNetworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_route_applies_to_both_launch_modes(self):
        env = LocalEnv(str(Path(self.enterContext(tempfile.TemporaryDirectory()))))
        manager = CommandManager()
        self.addAsyncCleanup(manager.aclose)
        route = Route('proxy', 'http://localhost:9988')
        values = process_route(route, {'UNRELATED': 'private'})
        self.assertNotIn('UNRELATED', values)
        tool = create_bash_tool(manager=manager, process_env=values)
        for action in ('run', 'start'):
            args = dict(action=action, command='echo "$HTTPS_PROXY"', wait_seconds=3)
            result = await tool.execute(ToolCallContext(action, 'bash', args, env))
            self.assertIn('http://localhost:9988', result.content[0].text)

    def test_modes_and_credentials(self):
        ambient = {'https_proxy': 'http://localhost:9988'}
        self.assertEqual({}, process_route(None, ambient))
        self.assertEqual('', process_route(Route(), ambient)['https_proxy'])
        self.assertEqual(ambient['https_proxy'], process_route(Route('environment'), ambient)['https_proxy'])
        with self.assertRaises(ValueError):
            process_route(Route('environment'), {'HTTPS_PROXY': 'http://user:pass@localhost:9988'})

    def test_local_path_validation(self):
        from fruitfly_agent.lab.catalog import builtin_catalog
        from fruitfly_agent.runtime_spec import MechanismSelection
        catalog = builtin_catalog()
        for invalid in (['relative'], ['/tmp', '/tmp/'], ['/tmp:/bin'], ['/a/../b'], ['']):
            with self.subTest(paths=invalid), self.assertRaises(ValueError):
                catalog.resolve((MechanismSelection('local-env', parameters={'extra_path': invalid}),))

    async def test_assembled_local_command_receives_path_and_route(self):
        from fruitfly_agent.core.config import AgentLoopConfig
        from fruitfly_agent.lab.catalog import AssemblyContext, assemble_lab, builtin_catalog
        from fruitfly_agent.runtime_spec import MechanismSelection
        from tests.support.faux_provider import FauxProvider
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        context = AssemblyContext(root, None, 'offline', lambda *args: None,
            process_environment={'PATH': '/usr/bin:/bin'},
            process_route=lambda name: {'HTTP_PROXY': 'http://localhost:9988'} if name == 'bash-tool' else {})
        runtime = assemble_lab(AgentLoopConfig(FauxProvider()), catalog=builtin_catalog(),
            selections=(MechanismSelection('local-env', parameters={'extra_path': [str(root)]}),
                        MechanismSelection('bash-tool')), context=context)
        tool = next(t for t in runtime.config.tools if t.name == 'bash')
        args = {'command': 'echo "$PATH $HTTP_PROXY"'}
        result = await tool.execute(ToolCallContext('run', 'bash', args, runtime.config.env))
        self.assertEqual(f'/usr/bin:/bin:{root} http://localhost:9988', result.content[0].text.strip())
