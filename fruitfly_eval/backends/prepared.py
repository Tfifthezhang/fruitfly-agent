"""Content-bound SDK inventory and immutable Agent package for process backends."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

from fruitfly_eval.installation import installation_identity, installation_material
from .material import Host, digest, fingerprint, read, write
from .process import retire


class EnginePreparation:
    def __init__(self, adapter):
        self.adapter = adapter

    def read_host(self, workspace, path):
        return Host.load(workspace, path, self.adapter.config.validate)

    def location(self, host, descriptor, variant):
        return host.cache / descriptor.benchmark_id / variant

    def probe(self, host, full):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / 'inventory.json'
            args = self.adapter.worker_command(host, 'probe', root)
            write(root / 'input.json', self.adapter.inputs(host, full))
            process = subprocess.Popen(args, cwd=root, env=self.adapter.worker_environment(
                host, root, Path(__file__).resolve().parents[2], False),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            try:
                if process.wait(timeout=120) or not output.is_file():
                    reason = read(root / 'failure.json')['reason'] if (root / 'failure.json').is_file() else 'SDK probe'
                    raise ValueError('isolated engine probe failed: ' + reason)
            except subprocess.TimeoutExpired:
                raise ValueError('engine probe timed out') from None
            finally:
                retire(process)
            return read(output)

    def identity(self, host, full):
        inputs = self.adapter.config.material(host.settings)
        if full:
            inputs.update(self.adapter.external_identity(host))
        return {'host': host.identity, 'engine': inputs, 'python': fingerprint(Path(host.settings['python']).resolve()),
                'controller': [sys.executable, sys.version]}

    def prepare(self, request, descriptor, host, *, package, tasks_only, progress):
        from fruitfly_eval.task_selection import select_prepared_tasks
        variant = request.benchmark.variant
        if progress:
            progress({'stage': 'inspect installed engine and tasks'})
        identity = self.identity(host, not tasks_only)
        inventory = self.probe(host, not tasks_only)
        if inventory['version'] != descriptor.version:
            raise ValueError('unexpected official SDK version')
        rows = inventory['tasks']
        ids = [item['id'] for item in rows]
        if not ids or len(set(ids)) != len(ids) or any(not isinstance(k, str) or not k for k in ids):
            raise ValueError('invalid official task inventory')
        if variant == 'smoke':
            rows = [r for r in rows if r['id'] == host.settings['smoke_task']]
            if len(rows) != 1:
                raise ValueError('exact smoke task absent from official inventory')
        base = self.location(host, descriptor, variant)
        receipt = {'benchmark': descriptor.benchmark_id, 'variant': variant, 'tasks': rows,
                   'inventory': digest(inventory), 'identity': identity, 'tasks_only': tasks_only}
        select_prepared_tasks({**receipt, 'id': 'pending'}, request.benchmark.task_names)
        if not tasks_only:
            if package is None:
                raise ValueError('missing native package')
            directory = uuid.uuid4().hex
            installation = installation_material(package).snapshot(base / directory)
            receipt['runtime'] = {'source': str(package), 'directory': directory, 'installation': installation}
        receipt['id'] = digest(receipt)
        write(base / ('tasks.json' if tasks_only else 'preparation.json'), receipt)
        return receipt

    def load(self, host, descriptor, variant):
        base = self.location(host, descriptor, variant)
        receipt = read(base / 'preparation.json')
        if not isinstance(receipt, dict) or not isinstance(receipt.get('runtime'), dict):
            raise ValueError('malformed engine receipt')
        if (receipt.get('id') != digest({k: v for k, v in receipt.items() if k != 'id'})
                or receipt.get('benchmark') != descriptor.benchmark_id or receipt.get('variant') != variant
                or receipt.get('tasks_only') is not False or receipt['identity'] != self.identity(host, True)):
            raise ValueError('preparation changed, prepare again')
        runtime = receipt['runtime']
        snapshot = base / runtime['directory']
        if snapshot.parent != base or snapshot.is_symlink():
            raise ValueError('invalid frozen package')
        expected = runtime['installation']
        if digest(installation_identity(Path(runtime['source']))) != digest(expected):
            raise ValueError('native source has changed')
        inventory = self.probe(host, True)
        tasks = inventory['tasks']
        if variant == 'smoke':
            tasks = [t for t in tasks if t['id'] == host.settings['smoke_task']]
        if digest(inventory) != receipt['inventory'] or tasks != receipt['tasks'] or not tasks:
            raise ValueError('engine or inventory changed')
        actual = []
        for path in sorted(snapshot.rglob('*')):
            if path.is_symlink():
                raise ValueError('linked frozen resource')
            if path.is_file():
                actual.append([path.relative_to(snapshot).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()])
        if sorted(actual) != expected['files']:
            raise ValueError('frozen package changed')
        return receipt

    def inspect(self, request, descriptor, host, *, receipt=None):
        try:
            from ..bridges.interaction.runtime import freeze_runtime
            current = receipt or self.load(host, descriptor, request.benchmark.variant)
            with tempfile.TemporaryDirectory() as directory:
                freeze_runtime(request, Path(directory) / 'bundle')
            return {'available': True, 'preparation_id': current['id'], 'task_count': len(current['tasks']),
                    'checks': [{'id': 'prepared', 'status': 'passed'}, {'id': 'profile', 'status': 'passed'}],
                    'model_access': 'unverified'}
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            return {'available': False, 'checks': [{'id': 'prepared', 'status': 'failed', 'detail': str(exc)}]}
