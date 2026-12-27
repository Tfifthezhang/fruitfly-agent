"""Private processes, stop tokens and deadline behavior without external SDKs."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from fruitfly_eval.backends.process import ProcessControl, environment, retire
from fruitfly_eval.backends.scheduling import schedule, Job
from fruitfly_eval.backends.material import write
from fruitfly_eval.contracts import ExecutionOptions


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_environment_does_not_leak_credentials(self):
        with patch.dict(os.environ, UNRELATED_KEY='private'):
            env = environment(self.root, [self.root], secrets=['SELECTED_KEY'],
                              credentials={'SELECTED_KEY': 'fixture', 'OTHER_KEY': 'private'})
        self.assertNotIn('UNRELATED_KEY', env)
        self.assertNotIn('OTHER_KEY', env)
        self.assertEqual(env['SELECTED_KEY'], 'fixture')
        with self.assertRaises(ValueError):
            environment(self.root, [self.root], secrets=['PYTHONPATH'], credentials={'PYTHONPATH': 'bad'})

    def test_retire_only_the_owned_process(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)
        self.addCleanup(retire, child)
        retire(child)
        self.assertIsNotNone(child.poll())

    def test_stop_is_confirmed_by_owner_and_deadline_prevents_dispatch(self):
        control = self.root / 'artifacts/engine/control.json'
        write(control, {'state': 'running'})
        def finish():
            for _ in range(100):
                if (control.parent / 'stop.json').exists():
                    write(control, {'state': 'finished'})
                    return
                time.sleep(.01)
        peer = threading.Thread(target=finish)
        peer.start()
        self.addCleanup(peer.join)
        self.assertEqual(ProcessControl('engine').stop(self.root)['state'], 'finished')
        write(control, {'state': 'cleanup_failed'})
        self.assertEqual(ProcessControl('engine').stop(self.root)['state'], 'cleanup_failed')
        job = Job(None, None, self.root, self.root, {}, [], time.monotonic()-1, threading.Event())
        self.assertEqual(schedule(job, [{'id': 'x'}], ExecutionOptions(), None), ([], 'TimeoutError'))

    def test_concurrent_attempts_and_error_not_scored(self):
        from fruitfly_eval.backends.metrics import report
        from fruitfly_eval.tau2 import metrics
        gate = threading.Barrier(2, timeout=3)
        def trial(plan):
            gate.wait()
            return {'trial_id': str(plan[0]), 'task_id': plan[1]['id'], 'metrics': [],
                    'status': 'error' if plan[-1] == 2 else 'failed'}
        job = SimpleNamespace(trial=trial, check=lambda: None, stopped=threading.Event())
        tasks = [{'id': 'only'}]
        rows, failure = schedule(job, tasks, ExecutionOptions(2, 2), None)
        self.assertIsNone(failure)
        values = {row['name']: row['value'] for row in report(rows, metrics, 2, tasks)}
        self.assertEqual(values['error_rate'], .5)
        self.assertEqual(values['success_rate'], 0)
        self.assertIsNone(values['pass_hat_2'])
