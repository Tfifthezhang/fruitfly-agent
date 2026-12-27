"""Descriptor and optional capabilities for engines with a native peer."""
from importlib.resources import files
from pathlib import Path
from typing import Any

from .base import BenchmarkDescriptor, BenchmarkVariant, PreflightResult
from ..backends.prepared import EnginePreparation
from ..backends.process import ProcessControl, environment
from ..contracts import EvaluationRequest


class InteractionAdapter:
    owner: str
    config: Any
    metrics: Any
    isolation: str
    host_path: str | None = None

    def __init__(self, selection, label):
        self.selection = selection
        key = self.owner + '-' + selection.replace('_', '-')
        self.descriptor = BenchmarkDescriptor(
            key, label, 'Native Session with official ' + label + ' evaluation',
            self.config.VERSION, '1', (
                BenchmarkVariant('smoke', 'Single-task smoke', 'Exact smoke_task pinned in backend file'),
                BenchmarkVariant('no_gpu', 'CPU tasks', 'All environment tasks use CPU'),
                BenchmarkVariant('full', 'Full selection', 'All tasks in this official selection')),
            ('success_rate', 'official_reward', 'error_rate', 'timeout_rate', 'latency_ms',
             'input_tokens', 'output_tokens', 'cost_usd', *self.metrics.NAMES),
            self.owner + '/' + selection, {'provider': True, 'control_plane': False,
                'task_environment': self.simulator, 'verifier': self.simulator}, self.isolation)
        self.preparation = EnginePreparation(self)
        self.control = ProcessControl(self.owner)

    simulator: bool = False

    @property
    def archive(self):
        from ..backends.archive import ProcessArchive
        return ProcessArchive(self.owner)

    def configure_host(self, path):
        self.host_path = path

    def initial_files(self):
        templates = files('fruitfly_eval.' + self.owner).joinpath('templates')
        names = ('eval-host.yaml', self.owner + '.yaml')
        return {name: templates.joinpath(name).read_text() for name in names}

    def host(self, workspace):
        path = self.host_path
        if path is not None and not Path(path).is_absolute():
            path = str(Path(path).absolute())
        return self.preparation.read_host(Path(workspace), path)

    def preflight(self, variant):
        try:
            host = self.host(Path.cwd())
            available = (self.preparation.location(host, self.descriptor, variant) / 'preparation.json').is_file()
            detail = 'run check to validate prepared identities' if available else 'run prepare first'
        except (ValueError, OSError, TypeError, KeyError) as exc:
            available, detail = False, str(exc)
        return PreflightResult(available, ({'id': 'engine', 'ok': available, 'detail': detail},))

    def inputs(self, host, full):
        return {'selection': self.selection, 'settings': host.settings, 'full': full}

    def worker_command(self, host, operation, root):
        return [host.settings['python'], '-B', '-P', '-m', 'fruitfly_eval.' + self.owner + '.worker',
                operation, str(root)]

    def worker_environment(self, host, home, package, run, credentials=None):
        sources = [package]
        if 'source' in host.settings:
            sources.append(Path(host.settings['source']) / 'src')
        return environment(home, sources, secrets=self.secrets(host) if run else (),
                           extra=self.config.environment(host.settings), credentials=credentials)

    def external_identity(self, host):
        return {}

    def secrets(self, host):
        return ()

    def cleanup(self, host, trial):
        pass

    def run(self, *, request_path, result_path, variant, progress=None):
        from ..backends.scheduling import run
        request = EvaluationRequest.read(request_path)
        if (request.benchmark.benchmark_id, request.benchmark.variant) != (self.descriptor.benchmark_id, variant):
            raise ValueError('unexpected engine request')
        run(self, request, self.host(request.runtime.working_directory), result_path, progress)
