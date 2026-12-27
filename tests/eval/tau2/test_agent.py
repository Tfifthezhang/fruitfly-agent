"""Preserve multi-tool turns and private user actions."""
import io
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace as Item
import unittest
from unittest.mock import Mock, patch
from fruitfly_eval.tau2.agent import FruitFlyTau2Agent
from fruitfly_eval.tau2 import worker
from fruitfly_eval.tau2.messages import tool_results
from fruitfly_eval.tau2.results import outcome
from fruitfly_eval.tau2.metrics import aggregate
from fruitfly_eval.bridges.interaction.client import InteractionClient
from fruitfly_agent.runtime_spec.interaction import send


class SimulationTests(unittest.TestCase):
    def test_official_exchange_and_batch_replay_protection(self):
        buf = io.BytesIO()
        send(buf, 'ready', 'input-1')
        send(buf, 'tool_calls', 'batch-1', calls=[dict(id=k, name='find', arguments={}) for k in 'ab'])
        send(buf, 'assistant_message', 'input-2', content='Done')
        send(buf, 'closed', 'input-3')
        source = io.BytesIO(buf.getvalue())
        target = io.BytesIO()
        stream = Item(readline=source.readline, write=target.write, flush=target.flush)
        env = Item(get_policy=lambda: 'policy', get_tools=lambda: [Item(openai_schema={
            'function': dict(name='find', description='Find', parameters={'type': 'object'})})])
        client = InteractionClient(stream)
        agent = FruitFlyTau2Agent(client, env)
        state = agent.get_init_state()
        with patch.dict(sys.modules, {'tau2.data_model.message': Item(AssistantMessage=Item, ToolCall=Item)}):
            action, state = agent.generate_next_message(Item(role='user', content='please find'), state)
            self.assertEqual([c.id for c in action.tool_calls], ['a', 'b'])
            batch = [Item(role='tool', requestor='assistant', error=False, id=k, content=k) for k in 'ab']
            with self.assertRaises(ValueError):
                client.results(tool_results(batch[0]))
            reply, state = agent.generate_next_message(Item(tool_messages=batch), state)
            self.assertEqual(reply.content, 'Done')
            with self.assertRaises(ValueError):
                client.results(tool_results(batch[0]))
            with self.assertRaises(ValueError):
                tool_results(Item(role='tool', requestor='user'))
        client.close()
        self.assertEqual(len(target.getvalue().splitlines()), 4)

    def test_worker_uses_selected_task_simulator_and_official_evaluator(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'pyproject.toml').write_text('[project]\nversion = "0.2.1-dev"')
        task = Item(id='42', user_scenario='private scenario')
        env = Item(user_tools=True, get_user_tools=lambda: ['private'],
                   get_policy=lambda: 'public', get_tools=lambda: [Item(openai_schema={
                       'function': dict(name='find', description='Find', parameters={'type': 'object'})})])
        registry = Mock()
        registry.get_tasks_loader.return_value.return_value = [task]
        registry.get_env_constructor.return_value.return_value = env
        simulator, orchestrator, evaluate = Mock(), Mock(), Mock()
        simulation = Item(task_id='42', messages=[], user_cost=None,
                          termination_reason='stop', model_dump=Mock(return_value={'task_id': '42'}))
        orchestrator.return_value.run.return_value = simulation
        evaluate.return_value = Item(reward=0, model_dump=Mock(return_value={'reward': 0}))
        modules = {'tau2': Item(__file__=str(root / 'src/tau2/__init__.py')),
                   'tau2.utils.utils': Item(DATA_DIR=root / 'data'), 'tau2.registry': Item(registry=registry),
                   'tau2.orchestrator.orchestrator': Item(Orchestrator=orchestrator),
                   'tau2.evaluator.evaluator': Item(EvaluationType=Item(ALL='all'), evaluate_simulation=evaluate),
                   'tau2.user.user_simulator': Item(UserSimulator=simulator)}
        payload = dict(selection='telecom', attempt=2, task_id='42', full=True, settings=dict(
            source=str(root), simulation=dict(seed=7, max_steps=8, max_errors=2, user_model='fixture')))
        peer = Mock()
        with patch.dict(sys.modules, modules):
            inventory = worker.probe(payload)
            self.assertEqual([t['name'] for t in inventory['tools']], ['find'])
            result = worker.execute(payload, peer, root)
        self.assertEqual(result['reward'], 0)
        self.assertEqual(orchestrator.call_args.kwargs['seed'], 8)
        self.assertEqual(simulator.call_args.kwargs['tools'], ['private'])
        evaluate.assert_called_once_with(domain='telecom', task=task, simulation=simulation,
                                         evaluation_type='all', solo_mode=False)
        peer.close.assert_called_once()
        self.assertTrue((root / 'official/evaluation.json').is_file())

    def test_metrics_use_complete_groups_and_preserve_unknown_usage(self):
        valid = [{'task_id': 'task', 'status': s} for s in ('passed', 'passed', 'failed', 'passed')]
        values = {m['name']: m['value'] for m in aggregate(valid, 4, [{'id': 'task'}])}
        self.assertEqual(values['pass_hat_2'], .5)
        self.assertEqual(values['pass_hat_4'], 0)
        value = outcome(Item(messages=[], task_id='a', termination_reason='stop', user_cost=None), Item(reward=0))
        self.assertIsNone(value['measurements']['simulator_input_tokens'])
        self.assertEqual(value['reward'], 0)
