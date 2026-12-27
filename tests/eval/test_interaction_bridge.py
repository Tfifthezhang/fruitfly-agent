"""Run both private peer processes, offline, against frozen source and configuration."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml
from fruitfly_eval.catalog import builtin_catalog
from fruitfly_eval.contracts import EvaluationRequest
from fruitfly_eval.execution import execute_request
from fruitfly_eval.service import check_evaluation, prepare_evaluation, organize_evaluation, stop_evaluation
from fruitfly_eval.tau2.configuration import source_identity
from tests.support.configuration import profile_document
from tests.support.run import _write_catalog


class InteractionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = self.root / 'runs'
        self.catalog = builtin_catalog()
        self.adapter = self.catalog.get('tau2-airline')
        state = self.root / '.fruitfly'
        _write_catalog(state / 'models.yaml', {'offline': 'offline'})
        profile = profile_document(executor='offline', mechanisms=[{'id': 'local-env'}])
        (state / 'default-config.yaml').write_text(yaml.safe_dump({
            'default_profile': 'base', 'profiles': {'base': profile}}))
        for name, content in self.adapter.initial_files().items():
            (state / name).write_text(content)
        self.source = self.root / 'engine'
        for path in ['pyproject.toml', 'src/tau2/sdk.py', 'data/tau2/sample']:
            item = self.source / path
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_text('fixture')
        config = state / 'tau2.yaml'
        settings = yaml.safe_load(config.read_text())
        settings.update(python=sys.executable, source=str(self.source), source_sha256=source_identity(self.source),
                        cache_root=str(self.root / 'cache'), smoke_task='one')
        settings['simulation'].update(user_model='fixture', secret_env=[])
        config.write_text(yaml.safe_dump(settings))
        self.request = EvaluationRequest.from_dict({'runtime': {'working_directory': str(self.root)},
            'benchmark': {'id': 'tau2-airline', 'variant': 'full', 'task_names': ['two']},
            'execution': {'attempts': 2, 'concurrency': 2, 'timeout_seconds': 30}})
        peer = Path(__file__).resolve().parents[1] / 'fixtures/interaction_peer.py'
        self.world = False
        original = subprocess.Popen

        def launch(command, **kw):
            if '-m' in command:
                index = command.index('-m')
                cmd = command[index + 1]
                self.assertIn(cmd, ('fruitfly_agent.run.interaction_host', 'fruitfly_eval.tau2.worker',
                                    'fruitfly_eval.appworld.worker'))
                if cmd == 'fruitfly_agent.run.interaction_host':
                    extra = ['world-host' if self.world else 'host']
                else:
                    extra = ['world'] if self.world else []
                command = [*command[:index], str(peer), *extra, *command[index + 2:]]
            return original(command, **kw)
        self.enterContext(patch.object(subprocess, 'Popen', side_effect=launch))
        self.enterContext(patch.dict(os.environ, TEST_API_KEY='offline'))

    def test_portable_run_keeps_native_history_and_official_zero(self):
        prepare_evaluation(self.request, catalog=self.catalog)
        self.assertTrue(check_evaluation(self.request, catalog=self.catalog)['available'])
        report, store = execute_request(self.request, output_root=self.output, catalog=self.catalog)
        self.assertEqual(report.status, 'completed', report.errors)
        self.assertEqual([json.loads(path.read_text())['status'] for path in sorted(store.trials.iterdir())],
                         ['passed', 'failed'])
        metrics = {m.name: m.value for m in report.metrics}
        self.assertEqual(metrics['pass_hat_1'], .5)
        self.assertEqual(metrics['pass_hat_2'], 0)
        self.assertIsNone(metrics['pass_hat_4'])
        self.assertEqual(metrics['input_tokens'], 30)
        self.assertEqual(stop_evaluation(store.path.name, output_root=self.output)['state'], 'finished')
        target = self.root / 'export'
        manifest = organize_evaluation(store.path, output=target, portable=True)
        self.assertEqual(len(manifest['trials']), 2)
        self.assertFalse(any(t['status'] == 'failed' for t in manifest['trials']))
        for path in target.rglob('*'):
            if path.is_file():
                self.assertNotIn(b'PROTECTED-GRADER', path.read_bytes())

    def test_application_world_smoke_uses_final_tool_without_an_extra_turn(self):
        self.world = True
        adapter = self.catalog.get('appworld-dev')
        state = self.root / '.fruitfly'
        for name, content in adapter.initial_files().items():
            (state / name).write_text(content)
        config = state / 'appworld.yaml'
        settings = yaml.safe_load(config.read_text())
        settings.update(python=sys.executable, root=str(self.source), cache_root=str(self.root / 'cache'),
                        smoke_task='abc_1')
        settings['sandbox']['image'] = 'sha256:' + '1' * 64
        config.write_text(yaml.safe_dump(settings))
        request = EvaluationRequest.from_dict({'runtime': {'working_directory': str(self.root)},
            'benchmark': {'id': 'appworld-dev', 'variant': 'smoke'}})
        self.enterContext(patch.object(adapter, 'external_identity', return_value={'image': 'fixture'}))
        self.enterContext(patch.object(adapter, 'cleanup'))
        prepare_evaluation(request, catalog=self.catalog)
        report, store = execute_request(request, output_root=self.output, catalog=self.catalog)
        self.assertEqual(report.status, 'completed', report.errors)
        metrics = {m.name: m.value for m in report.metrics}
        self.assertEqual(metrics['tgc'], 1)
        self.assertIsNone(metrics['sgc'])
        self.assertEqual(metrics['input_tokens'], 10)
        self.assertEqual(metrics['execution_count'], 1)
        self.assertTrue((store.artifacts / 'appworld/trials/000000/official/evaluation.json').is_file())

    def test_tasks_only_and_stale_source(self):
        receipt = prepare_evaluation(self.request, catalog=self.catalog, tasks_only=True)
        self.assertTrue(receipt['tasks_only'])
        self.assertFalse(check_evaluation(self.request, catalog=self.catalog)['available'])
        prepare_evaluation(self.request, catalog=self.catalog)
        (self.source / 'src/tau2/sdk.py').write_text('changed')
        self.assertFalse(check_evaluation(self.request, catalog=self.catalog)['available'])
