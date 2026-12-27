"""A bounded number of private peer pairs, one deadline and explicit cleanup."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

from fruitfly_agent.providers.config import load_env
from fruitfly_agent.providers.workspace import WorkspacePaths
from .material import read, write
from .metrics import metric, report, unit
from .process import environment, retire
from ..bridges.interaction.runtime import freeze_runtime
from ..contracts import RESULT_SCHEMA_VERSION
from ..task_selection import select_prepared_tasks
from ..usage import retained_usage


@dataclass
class Job:
    adapter: Any
    host: Any
    root: Path
    package: Path
    credentials: dict
    executor_keys: list
    deadline: float
    stopped: threading.Event

    def check(self):
        if time.monotonic() >= self.deadline:
            raise TimeoutError('job deadline')
        if self.stopped.is_set() or (self.root / 'stop.json').exists():
            raise InterruptedError('evaluation stopped')

    def execute(self, trial):
        agent = trial / 'agent'
        agent.mkdir(mode=0o700)
        with ExitStack() as stack:
            left, right = socket.socketpair()
            stack.enter_context(left)
            stack.enter_context(right)

            def stop_peer(process):
                try:
                    retire(process)
                except Exception:
                    self.stopped.set()
                    write(trial / 'cleanup-failed.json', {'confirmed': False})
                    raise

            def start(command, cwd, env, channel):
                self.check()
                proc = subprocess.Popen(command, cwd=cwd, env=env, pass_fds=(channel.fileno(),),
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True)
                stack.callback(stop_peer, proc)
                channel.close()
                return proc

            native = start([sys.executable, '-P', '-B', '-m', 'fruitfly_agent.run.interaction_host',
                            str(left.fileno()), str(self.root / 'bundle')], agent,
                           environment(agent, [self.package], secrets=self.executor_keys, credentials=self.credentials), left)
            engine = start([*self.adapter.worker_command(self.host, 'trial', trial), str(right.fileno())],
                           trial, self.adapter.worker_environment(self.host, trial / 'home', self.package, True, self.credentials), right)
            while engine.poll() is None or native.poll() is None:
                self.check()
                if engine.poll() or native.poll():
                    break
                time.sleep(.05)
            if engine.poll() != 0 or native.poll() != 0:
                raise RuntimeError('interaction failed')

    def trial(self, plan):
        index, task, attempt = plan
        ident = f'{index:06d}'
        directory = self.root / 'trials' / ident
        directory.mkdir(mode=0o700, parents=True)
        identity = {'task_id': task['id'], 'attempt': attempt, 'trial_id': ident}
        write(directory / 'identity.json', identity)
        write(directory / 'input.json', {**self.adapter.inputs(self.host, True), **identity})
        start = time.monotonic()
        record = {'trial_id': ident, 'task_id': task['id'], 'execution': {'attempt': attempt}}
        values = {}
        try:
            try:
                self.execute(directory)
            finally:
                try:
                    self.adapter.cleanup(self.host, directory)
                except Exception:
                    self.stopped.set()
                    write(directory / 'cleanup-failed.json', {'confirmed': False})
                    raise
            data = read(directory / 'outcome.json')
            if data['task_id'] != task['id'] or type(data['reward']) not in (float, int) or data['reward'] not in (0, 1):
                raise ValueError('invalid official outcome')
            measurements = data['measurements']
            if (not isinstance(data['termination'], str) or not data['termination']
                    or not isinstance(measurements, dict)
                    or set(measurements).difference(self.adapter.metrics.COUNTERS)
                    or any(v is not None and (type(v) not in (int, float) or not math.isfinite(v) or v < 0)
                           for v in measurements.values())):
                raise ValueError('invalid trial measurements')
            values.update(measurements, official_reward=data['reward'])
            record['status'] = 'passed' if data['reward'] else 'failed'
            record['execution'].update(state='completed', termination=data['termination'])
        except Exception as exc:
            reason = type(exc).__name__
            if (directory / 'failure.json').is_file():
                reason = read(directory / 'failure.json')['reason']
            record.update(status='error', error={'type': reason})
            record['execution'].update(state='error')
        agent = directory / 'agent'
        if (agent / 'runtime.json').is_file():
            record['runtime'] = read(agent / 'runtime.json')
        if (agent / 'model-usage.json').is_file():
            usage, _ = retained_usage(agent)
            values.update({name: usage.get(name) for name in ('input_tokens', 'output_tokens')})
        values['latency_ms'] = round((time.monotonic() - start) * 1000)
        record['metrics'] = [metric(k, v, 1, unit(k)) for k, v in values.items()]
        write(directory / 'result.json', record)
        return record


def schedule(job, tasks, options, progress):
    plan = iter((i * options.attempts + attempt - 1, task, attempt)
                for i, task in enumerate(tasks) for attempt in range(1, options.attempts + 1))
    results = []
    futures = set()
    failure = None
    with ThreadPoolExecutor(max_workers=options.concurrency) as pool:
        try:
            while True:
                job.check()
                while len(futures) < options.concurrency:
                    item = next(plan, None)
                    if item is None:
                        break
                    futures.add(pool.submit(job.trial, item))
                if not futures:
                    break
                done, futures = wait(futures, timeout=.1, return_when=FIRST_COMPLETED)
                for future in done:
                    row = future.result()
                    results.append(row)
                    if progress:
                        progress({'type': 'trial', 'trial_id': row['trial_id'], 'status': row['status']})
        except (KeyboardInterrupt, Exception) as exc:
            failure = type(exc).__name__
            job.stopped.set()
            for future in futures:
                if not future.cancel():
                    results.append(future.result())
    return sorted(results, key=lambda r: r['trial_id']), failure


def run(adapter, request, host, result_path, progress):
    options = request.execution
    deadline = time.monotonic() + options.timeout_seconds
    root = result_path.parent.resolve() / adapter.owner
    root.mkdir(mode=0o700)
    write(root / 'control.json', {'state': 'running'})
    try:
        backend = adapter.preparation
        descriptor = adapter.descriptor
        variant = request.benchmark.variant
        receipt = backend.load(host, descriptor, variant)
        selected = select_prepared_tasks(receipt, request.benchmark.task_names)
        tasks = selected['tasks']
        write(root / 'preparation.json', selected)
        package = backend.location(host, descriptor, variant) / receipt['runtime']['directory']
        names = freeze_runtime(request, root / 'bundle')
        available = {**load_env(WorkspacePaths(host.workspace).secret_file()), **os.environ}
        credentials = {name: available.get(name) for name in (*names, *adapter.secrets(host))}
        if not all(credentials.values()):
            raise ValueError('missing executor or simulator credentials')
        snapshot = {'preparation': receipt['id'], 'profile': read(root / 'bundle/snapshot.json')['profile'],
                    'isolation': descriptor.isolation, 'attempts': options.attempts}
        write(root / 'runtime.json', snapshot)
        job = Job(adapter, host, root, package, credentials, names, deadline, threading.Event())
        trials, failure = schedule(job, tasks, options, progress)
        expected = len(tasks) * options.attempts
        metrics = (report(trials, adapter.metrics, options.attempts, tasks)
                   if len(trials) == expected and not failure else [])
        write(root / 'metrics.json', metrics)
        status = 'failed' if failure or len(trials) != expected or all(
            t['status'] == 'error' for t in trials) else 'completed'
        write(result_path, {'schema_version': RESULT_SCHEMA_VERSION, 'status': status,
            'trials': trials, 'runtime_snapshot': snapshot, 'metrics': metrics,
            'errors': {'runner': failure} if failure else {},
            'artifacts': [{'kind': adapter.owner, 'path': str(root)}],
            'coverage': {'observed_results': len(trials), 'expected_attempts': expected,
                         'missing_results': expected - len(trials), 'unexpected_results': 0}})
    finally:
        confirmed = not any(root.glob('trials/*/cleanup-failed.json'))
        write(root / 'cleanup.json', {'confirmed': confirmed})
        write(root / 'control.json', {'state': 'finished' if confirmed else 'cleanup_failed'})
