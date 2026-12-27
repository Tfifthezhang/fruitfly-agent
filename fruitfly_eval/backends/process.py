"""One private process group per peer, scoped cancellation, no ambient credentials."""
import os
from pathlib import Path
import signal
import subprocess
import time
from .material import read, write


def environment(home, sources, *, secrets=(), extra=None, credentials=None):
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    values = {'PATH': os.environ.get('PATH', os.defpath), 'HOME': str(home),
              'PYTHONPATH': os.pathsep.join(map(str, sources)), 'PYTHONNOUSERSITE': '1',
              'PYTHONDONTWRITEBYTECODE': '1', 'TMPDIR': str(home), **(extra or {})}
    supplied = os.environ if credentials is None else credentials
    for key in secrets:
        if key in values or key.startswith(('PYTHON', 'LD_', 'DYLD_')):
            raise ValueError('credential name conflicts with process environment')
        if not supplied.get(key):
            raise ValueError('missing credential variable: ' + key)
        values[key] = supplied[key]
    return values


def retire(process):
    if process.poll() is None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, sig)
                process.wait(timeout=3)
                break
            except ProcessLookupError:
                process.wait(timeout=3)
                break
            except subprocess.TimeoutExpired:
                continue
    if process.poll() is None:
        raise RuntimeError('process retirement unconfirmed')


class ProcessControl:
    def __init__(self, owner):
        self.owner = owner

    def stop(self, evaluation: Path):
        root = evaluation / 'artifacts' / self.owner
        if root.is_symlink() or root.parent.is_symlink():
            raise ValueError('invalid control directory')
        record = root / 'control.json'
        if record.is_symlink():
            raise ValueError('invalid control record')
        if not record.exists() and (evaluation / 'report.json').is_file():
            return {'state': 'finished'}
        state = read(record)['state']
        if state in ('finished', 'cleanup_failed'):
            return {'state': state}
        write(root / 'stop.json', {'stop': True})
        until = time.monotonic() + 8
        while time.monotonic() < until:
            state = read(record)['state']
            if state in ('finished', 'cleanup_failed'):
                return {'state': state}
            time.sleep(.1)
        return {'state': 'pending'}
