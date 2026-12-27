"""Docker boundary. No image pulls, host execution fallback or shared writable world."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid

from ..backends.material import read, write
from .configuration import VERSION


def docker_env():
    socket = Path.home() / '.docker/run/docker.sock'
    if socket.is_socket():
        return {'DOCKER_HOST': 'unix://' + str(socket)}
    return {}


def inspect_image(box):
    try:
        p = subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', box['image']],
                           capture_output=True, text=True, timeout=15, check=True)
    except subprocess.SubprocessError:
        raise ValueError('pinned AppWorld image unavailable locally') from None
    return {'image': p.stdout.strip()}


def cleanup(trial):
    marker = trial / 'container.json'
    if not marker.is_file():
        return
    identity = read(marker)
    name = identity['name']
    if not name.startswith('ff-appworld-') or not name.removeprefix('ff-appworld-').isalnum():
        raise ValueError('invalid sandbox control')
    query = subprocess.run(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'name=^/' + name + '$',
                            '--filter', 'label=fruitfly.owner=' + identity['owner']],
                           check=True, capture_output=True, text=True, timeout=8)
    for container in query.stdout.splitlines():
        subprocess.run(['docker', 'rm', '-f', container], capture_output=True, check=True, timeout=8)


def public_data(data, task, target):
    # Only the selected world and API reference cross into code execution.
    for name in ('api_docs', 'base_dbs', 'tasks/' + task + '/dbs'):
        shutil.copytree(data / name, target / name)
    spec = Path('tasks') / task / 'specs.json'
    shutil.copyfile(data / spec, target / spec)


def command(box, mode, task, data, outputs, identity):
    return ['docker', 'run', '--pull=never', '--name', identity['name'],
            '--label', 'fruitfly.owner=' + identity['owner'], '--rm', '-i', '--network=none',
            '--cap-drop=ALL', '--security-opt=no-new-privileges', '--pids-limit=128',
            '--memory', str(box['memory_mb']) + 'm', '--cpus', str(box['cpu_count']),
            '--read-only', '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m',
            '--user', f'{os.getuid()}:{os.getgid()}', '-e', 'HOME=/tmp',
            '-e', 'APPWORLD_ROOT=/world', '-w', '/world',
            '-v', str(Path(__file__).with_name('container.py')) + ':/entry.py:ro',
            '-v', str(data) + ':/world/data:ro',
            '-v', str(outputs) + ':/world/experiments:rw',
            '--entrypoint', 'python', box['image'], '-I', '-B', '/entry.py', mode, task, VERSION]


@contextmanager
def launch(root, settings, mode, task):
    data = Path(settings['root']) / 'data'
    outputs = root / 'experiments'
    outputs.mkdir(exist_ok=True)
    if mode == 'execute':
        public_data(data, task, root / 'public')
        data = root / 'public'
    elif any(p.is_symlink() or not (p.is_dir() or p.is_file()) for p in outputs.rglob('*')):
        raise ValueError('unsafe world output')
    identity = {'name': 'ff-appworld-' + uuid.uuid4().hex, 'owner': uuid.uuid4().hex}
    write(root / 'container.json', identity)
    args = command(settings['sandbox'], mode, task, data, outputs, identity)
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        yield process
        process.stdin.close()
        if process.wait(timeout=30):
            raise RuntimeError('AppWorld sandbox exited with error')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        process.stdin.close()


def exchange(process, message=None):
    if message is not None:
        process.stdin.write(json.dumps(message).encode() + b'\n')
        process.stdin.flush()
    raw = process.stdout.readline(16 * 1024 * 1024)
    if not raw.endswith(b'\n'):
        raise ValueError('incomplete AppWorld response')
    return json.loads(raw)
