"""Frozen source and wheel resources remain executable and content-bound."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

from fruitfly_eval.harbor.host import HostConfig
from fruitfly_eval.harbor.material import check_material, prepare_material, source_snapshot
from fruitfly_eval.installation import SOURCE_FILES, installation_identity, validate_installation
from tests.architecture.checks import ROOT
from tests.support.harbor import prepared_harbor


class MaterialResourceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def source(self):
        root = self.root / 'package'
        root.mkdir()
        for name in SOURCE_FILES:
            (root / name).write_text('Fixture build input')
        for name in ('fruitfly_agent', 'fruitfly_eval'):
            (root / name).mkdir()
            (root / name / '__init__.py').write_text('')
        (root / 'fruitfly_agent/assets').mkdir()
        (root / 'fruitfly_agent/assets/settings.txt').write_text('initial')
        (root / 'pyproject.toml').write_text(
            '[project]\nname="fruitfly-agent"\nversion="0.1"\n'
            '[tool.setuptools.package-data]\nfruitfly_agent=["assets/settings.txt", "assets/*.json"]\n')
        return root

    def test_frozen_entry_points_ignore_packages_in_the_task_working_directory(self):
        target, task = self.root / 'frozen', self.root / 'task'
        source_snapshot(ROOT, target)
        for name in ('eval', 'fruitfly_eval', 'fruitfly_agent'):
            package = task / name
            package.mkdir(parents=True)
            (package / '__init__.py').write_text("raise RuntimeError('task package must not be imported')")
        environment = {**os.environ, 'PYTHONPATH': str(target), 'PYTHONDONTWRITEBYTECODE': '1'}
        for arguments in (['-m', 'fruitfly_agent', '--help'],
                          ['-m', 'fruitfly_eval.harbor.supervisor', '--record', str(self.root / 'absent.json'), '--stop'],
                          ['-c', 'import fruitfly_agent,fruitfly_eval; print(fruitfly_agent.__file__); print(fruitfly_eval.__file__)']):
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, '-P', *arguments], cwd=task, env=environment,
                                        capture_output=True, text=True, timeout=20)
                self.assertEqual(0, result.returncode, result.stderr)
                if arguments[0] == '-c':
                    self.assertTrue(all(Path(line).is_relative_to(target) for line in result.stdout.splitlines()))

    def test_declared_resources_are_copied_hashed_and_missing_named_resources_reject(self):
        source = self.source()
        (source / 'fruitfly_agent/assets/extra.json').write_text('{"enabled":true}')
        resource = source / 'fruitfly_agent/assets/settings.txt'
        original = installation_identity(source)
        resource.write_text('changed')
        self.assertNotEqual(original['sha256'], installation_identity(source)['sha256'])
        target = self.root / 'snapshot'
        identity = source_snapshot(source, target)
        self.assertEqual('changed', (target / 'fruitfly_agent/assets/settings.txt').read_text())
        self.assertIn('fruitfly_agent/assets/settings.txt', dict(identity['files']))
        self.assertEqual('{"enabled":true}', (target / 'fruitfly_agent/assets/extra.json').read_text())
        resource.unlink()
        with self.assertRaisesRegex(ValueError, 'resource'):
            validate_installation(source)

    def test_source_and_wheel_snapshots_import_providers_and_load_templates_in_isolation(self):
        wheel = self.root / 'fruitfly_agent-0.1-py3-none-any.whl'
        with zipfile.ZipFile(wheel, 'w') as archive:
            for directory in ('fruitfly_agent', 'fruitfly_eval'):
                for path in (ROOT / directory).rglob('*'):
                    if path.is_file() and path.suffix in {'.py', '.yaml', '.md'} and '__pycache__' not in path.parts:
                        archive.write(path, path.relative_to(ROOT).as_posix())
            archive.writestr('fruitfly_agent-0.1.dist-info/METADATA', 'Name: fruitfly-agent\nVersion: 0.1\n')
        for name, package in (('source', ROOT), ('wheel', wheel)):
            with self.subTest(material=name):
                target = self.root / name
                source_snapshot(package, target)
                code = '''
import sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
import fruitfly_agent.providers as providers
from fruitfly_agent.providers.services import builtin_services
from fruitfly_agent.experiments.scaffolding import workspace_templates
assert Path(providers.__file__).is_relative_to(root)
import fruitfly_agent.providers.gateway.access as access_module
import fruitfly_eval.harbor.model_access as model_access_module
assert Path(access_module.__file__).is_relative_to(root)
assert Path(model_access_module.__file__).is_relative_to(root)
from fruitfly_eval.benchmarks.workbuddy import WorkBuddyCodeAdapter
from fruitfly_eval.workbuddy.configuration import RunnerSettings
assert Path(sys.modules[RunnerSettings.__module__].__file__).is_relative_to(root)
inputs = WorkBuddyCodeAdapter().initial_files()
assert 'workbuddy-runner.yaml' in inputs
assert 'backend:' in inputs['eval-host.yaml']
from fruitfly_eval.catalog import builtin_catalog as benchmark_catalog
import fruitfly_agent.run.interaction_host.session as peer
import fruitfly_eval.appworld.container as sandbox_entry
import fruitfly_eval.tau2.worker as simulator
for module in (peer, sandbox_entry, simulator):
    assert Path(module.__file__).is_relative_to(root)
for identifier, name in [('tau2-retail', 'tau2'), ('appworld-dev', 'appworld')]:
    settings = benchmark_catalog().get(identifier).initial_files()
    assert 'backend:' in settings['eval-host.yaml']
    assert 'smoke_task:' in settings[name + '.yaml']
assert 'appworld' not in sys.modules and 'tau2' not in sys.modules
import fruitfly_eval.harbor.access_files as access_files
assert Path(access_files.__file__).is_relative_to(root)
access_files._operate('identity', '0' * 32)
from fruitfly_agent.providers.chat_codec import ChatReasoning
reasoning = ChatReasoning()
assert reasoning.consume({'reasoning': 'Plan'}) == 'Plan'
assert reasoning.replay() == {'reasoning': 'Plan'}
assert {item.id for item in builtin_services()} >= {'openai', 'anthropic', 'deepseek', 'qwen'}
templates = workspace_templates()
assert 'default-config.yaml' in templates
assert set(templates) == {'default-config.yaml', 'models.yaml'}
import yaml
assert (root / 'fruitfly_agent/lab/context_manager/reduction/methods/layered_compaction/defaults.yaml').is_file()
assert 'layered-compaction:' in templates['default-config.yaml']
from fruitfly_agent.lab.context_manager.reduction import LayeredCompactionConfig
assert LayeredCompactionConfig().mode == 'deterministic'
from fruitfly_agent.lab.catalog import builtin_catalog
from fruitfly_agent.lab.catalog.defaults import read_default
assert read_default(builtin_catalog(), 'base_prompt')[0].role == 'H'
assert read_default(builtin_catalog(), 'skill-library')[0].role == 'S'
from fruitfly_agent.lab.context_manager.augmentation.skills.library import builtin_entries
assert len(builtin_entries()) == 5
assert read_default(builtin_catalog(), 'file-memory')[0].role == 'H'
assert read_default(builtin_catalog(), 'improvement-editor')[0].role == 'I'
from fruitfly_agent.lab.improvement.grouping.registration import normalize as grouping_parameters
from fruitfly_agent.lab.improvement.grouping.methods.coding_causal_contrastive import plan_stage_contrastive
assert grouping_parameters({'settings': {'method': 'text'}})['settings']['batch_size'] == 1
assert grouping_parameters({'settings': {'method': 'coding_causal_contrastive'}})['instructions']['profile']
assert Path(sys.modules[plan_stage_contrastive.__module__].__file__).is_relative_to(root)
assert Path(__import__('fruitfly_agent.lab.context_manager.reduction', fromlist=['']).__file__).is_relative_to(root)
assert 'experiment.yaml' not in templates
assert 'experiment.yaml' in workspace_templates(source='task-set', benchmark='terminal-bench-4')
import fruitfly_eval.harbor.evidence_capture as capture_module
assert Path(capture_module.__file__).is_relative_to(root)
assert capture_module.capture_policy()['capture_seconds'] == 60
work = root.parent / ('capture-work-' + root.name)
work.mkdir()
(work / 'answer.txt').write_text('frozen output')
saved = root.parent / ('capture-output-' + root.name)
capture_module.capture(work, saved, phase='baseline')
(work / 'answer.txt').write_text('changed output')
receipt = capture_module.capture(work, saved)
assert receipt['status'] == 'complete'
assert (saved / receipt['files'][0]['archive_path']).read_text() == 'changed output'
from fruitfly_agent.lab.improvement.execution import builtin_executions
assert {d.execution_id for d in builtin_executions().definitions()} == {'agent-task', 'memory-learning'}
from fruitfly_agent.run import main
sys.argv = ['fruitfly-agent', '--help']
main()
'''
                result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(target)],
                    cwd=self.root, capture_output=True, text=True, timeout=20)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn('usage:', result.stdout)

    def test_resource_changes_create_fresh_preparation_and_old_formats_require_prepare(self):
        source = self.source()
        host, _ = prepared_harbor(self.root)
        (self.root / 'runtime').mkdir()
        (self.root / 'runtime/python').write_text('offline runtime identity fixture')
        first = prepare_material(host, source)
        resource = source / 'fruitfly_agent/assets/settings.txt'
        resource.write_text('new content')
        second = prepare_material(host, source)
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual('initial', (Path(first['source']) / resource.relative_to(source)).read_text())
        self.assertEqual('new content', (Path(second['source']) / resource.relative_to(source)).read_text())
        check_material(host, first)
        old = {**first, 'installation': {**first['installation'], 'schema_version': 1}}
        with self.assertRaisesRegex(ValueError, 'format changed; run eval prepare'):
            check_material(host, old)

    def test_source_excludes_undeclared_local_state_and_rejects_resource_symlinks(self):
        source = self.source()
        (source / '.env').write_text('OFFLINE_PLACEHOLDER=private')
        (source / 'fruitfly_agent/.env').write_text('OFFLINE_PLACEHOLDER=private')
        (source / 'fruitfly_agent/unregistered.yaml').write_text('private: fixture')
        target = self.root / 'snapshot'
        source_snapshot(source, target)
        for name in ('.env', 'fruitfly_agent/.env', 'fruitfly_agent/unregistered.yaml'):
            self.assertFalse((target / name).exists())
        resource = source / 'fruitfly_agent/assets/settings.txt'
        resource.unlink()
        resource.symlink_to(source / '.env')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            validate_installation(source)

    def test_wheel_record_missing_resources_and_unsafe_files_reject_before_freezing(self):
        wheel = self.root / 'broken.whl'
        for name in ('fruitfly_agent/providers/services.yaml', 'fruitfly_agent/../escape.py', 'fruitfly_agent/.env'):
            with self.subTest(member=name):
                with zipfile.ZipFile(wheel, 'w') as archive:
                    archive.writestr('fruitfly_agent/__init__.py', '')
                    archive.writestr('fruitfly_eval/__init__.py', '')
                    archive.writestr('fruitfly_agent-0.1.dist-info/METADATA', 'Name: fruitfly-agent\nVersion: 0.1\n')
                    if name.endswith('services.yaml'):
                        archive.writestr('fruitfly_agent-0.1.dist-info/RECORD', name + ',,\n')
                    else:
                        archive.writestr(name, 'invalid fixture material')
                with self.assertRaises(ValueError):
                    source_snapshot(wheel, self.root / 'rejected')
                self.assertFalse((self.root / 'rejected').exists())

    def test_repeated_host_yaml_keys_cannot_discard_task_patches_or_nested_settings(self):
        path = self.root / 'host.yaml'
        prefix = ('agent:\n  python: /opt/runtime/bin/python\n  mounts:\n'
                  '    - source: ./runtime\n      target: /opt/runtime\n')
        for suffix in ('task_patches: [{task: sample, path: tests/test.sh, old: a, new: b}]\ntask_patches: []\n',
                       'dependencies:\n  offline: true\n  offline: false\n'):
            with self.subTest(yaml=suffix):
                path.write_text(prefix + suffix)
                with self.assertRaisesRegex(ValueError, 'distinct|duplicate'):
                    HostConfig.read(self.root, path)
