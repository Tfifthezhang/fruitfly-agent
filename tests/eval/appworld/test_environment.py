"""No official package, Docker daemon or inference required."""
import io
import sys
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from fruitfly_eval.appworld import container, worker
from fruitfly_eval.appworld.environment import interact
from fruitfly_eval.appworld.metrics import aggregate
from fruitfly_eval.appworld.sandbox import command, public_data


class WorldTests(unittest.TestCase):
    def test_world_persists_until_completion(self):
        process = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(
            b'{"instruction":"task"}\n{"completed":false,"content":"ok"}\n'
            b'{"completed":true,"content":"done"}\n'))
        client = Mock()
        def call(code):
            return {'type': 'tool_calls', 'calls': [{'id': code, 'name': 'appworld_execute',
                                                     'arguments': {'code': code}}]}
        client.user.return_value = call('x=1')
        client.results.side_effect = [call('print(x)'), {'type': 'assistant_message'}]
        self.assertEqual(interact(client, process), (True, 2, 0))
        self.assertIn(b'print(x)', process.stdin.getvalue())
        self.assertTrue(client.results.call_args.args[0][0]['terminate'])

    def test_sandbox_separates_answers_and_attempts(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ('api_docs', 'base_dbs', 'tasks/a_1/dbs', 'tasks/a_1/ground_truth', 'tasks/a_2'):
            (root / 'data' / name).mkdir(parents=True)
        (root / 'data/tasks/a_1/specs.json').write_text('{}')
        public_data(root / 'data', 'a_1', root / 'public')
        self.assertFalse((root / 'public/tasks/a_1/ground_truth').exists())
        self.assertFalse((root / 'public/tasks/a_2').exists())
        args = command(dict(image='pin', cpu_count=1, memory_mb=2048), 'execute', 'a_1',
                       root / 'public', root / 'outputs', dict(name='test', owner='test'))
        self.assertIn('--pull=never', args)
        self.assertIn('--network=none', args)
        self.assertNotIn(str(root / 'data'), ' '.join(args))

    def test_task_probe_requires_private_material_only_for_full_preparation(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        task = root / 'data/tasks/abc_1'
        task.mkdir(parents=True)
        (task / 'specs.json').write_text('{}')
        payload = dict(selection='dev', settings=dict(root=str(root)), full=False)
        sdk = SimpleNamespace(load_task_ids=Mock(return_value=['abc_1']))
        modules = {'appworld': sdk, 'appworld.common.constants': SimpleNamespace(DATA_VERSION='fixture')}
        with patch.dict(sys.modules, modules), patch.object(worker, 'version', return_value='fixture'):
            self.assertEqual(worker.probe(payload)['tasks'], [{'id': 'abc_1', 'scenario': 'abc'}])
            sdk.load_task_ids.assert_called_once_with('dev')
            payload['full'] = True
            with self.assertRaises(ValueError):
                worker.probe(payload)
            for name in ('ground_truth', 'dbs'):
                (task / name).mkdir()
            self.assertEqual(worker.probe(payload)['data_version'], 'fixture')

    def test_official_entry_saves_world_then_scores_with_fresh_evaluator(self):
        from unittest.mock import MagicMock
        sdk = MagicMock()
        world = sdk.AppWorld.return_value.__enter__.return_value
        world.task.instruction = 'visible'
        world.execute.return_value = 'ok'
        world.task_completed.return_value = True
        evaluate = Mock()
        tracker = evaluate.return_value
        tracker.passes, tracker.failures, tracker.success = [], ['failed'], False
        tracker.to_dict.return_value = {'failure_count': 1}
        modules = {'appworld': sdk, 'appworld.evaluator': SimpleNamespace(evaluate_task=evaluate)}
        stream = io.StringIO('{"type":"execute","code":"print(1)"}\n{"type":"finish"}\n')
        with (patch.dict(sys.modules, modules), patch.object(container.importlib.metadata, 'version', return_value='fixture'),
              patch.object(sys, 'stdin', stream), patch.object(container, 'reply') as reply):
            container.main('execute', 'abc_1', 'fixture')
            self.assertFalse(sdk.AppWorld.call_args.kwargs['load_ground_truth'])
            world.execute.assert_called_once_with('print(1)')
            world.save.assert_called_once()
            evaluate.assert_not_called()
            container.main('score', 'abc_1', 'fixture')
            self.assertEqual(reply.call_args.args[0]['reward'], 0)
            tracker.failures = []
            with self.assertRaises(ValueError):
                container.main('score', 'abc_1', 'fixture')

    def test_scenarios_are_not_mixed_across_attempts(self):
        tasks = [{'id': 'a_' + str(i), 'scenario': 'a'} for i in range(3)]
        valid = [{'task_id': row['id'], 'status': 'passed', 'execution': {'attempt': 1}} for row in tasks]
        valid[-1]['execution']['attempt'] = 2
        self.assertIsNone(list(aggregate(valid, 2, tasks))[1]['value'])
        valid[-1].update(status='failed', execution={'attempt': 1})
        tgc, sgc = aggregate(valid, 1, tasks)
        self.assertAlmostEqual(tgc['value'], 2/3)
        self.assertEqual(sgc['value'], 0)
