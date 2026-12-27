"""Local, explicit inputs for independently installed interaction engines."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import os
import re
import tempfile
from fruitfly_agent.core.configuration_resources import decode_yaml


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as stream:
        json.dump(value, stream, allow_nan=False, sort_keys=True)
    os.replace(stream.name, path)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def fingerprint(root):
    if root.is_symlink() or not root.exists():
        raise ValueError('missing or linked material: ' + str(root))
    rows = []
    for path in sorted(root.rglob('*')) if root.is_dir() else [root]:
        relative = path.relative_to(root)
        if '__pycache__' in relative.parts or path.suffix == '.pyc':
            continue
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError('unsupported engine file: ' + str(relative))
        if path.is_file():
            with path.open('rb') as stream:
                rows.append((relative.as_posix(), hashlib.file_digest(stream, 'sha256').hexdigest()))
    if not rows:
        raise ValueError('empty material: ' + str(root))
    return digest(rows)


def fields(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError('expected exactly these settings: ' + ', '.join(sorted(keys)))
    return value


def positive(value):
    if type(value) is not int or value < 1:
        raise ValueError('expected a positive integer')
    return value


def absolute(value):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError('engine paths must be absolute')
    return Path(value)


@dataclass(frozen=True)
class Host:
    workspace: Path
    path: Path
    settings: dict
    identity: str

    @property
    def cache(self):
        return Path(self.settings['cache_root'])

    @classmethod
    def load(cls, workspace, path, validate):
        source = Path(path or workspace / '.fruitfly/eval-host.yaml').absolute()
        entry = fields(decode_yaml(source.read_bytes()), ['backend'])
        name = fields(entry['backend'], ['file'])['file']
        if not isinstance(name, str) or not name.strip():
            raise ValueError('missing backend.file')
        backend = source.parent / name
        value = decode_yaml(backend.read_bytes())
        validate(value)
        cache = absolute(value['cache_root'])
        if cache.is_symlink():
            raise ValueError('cache root must not be a link')
        python = absolute(value['python'])
        if not python.is_file() or not os.access(python, os.X_OK):
            raise ValueError('missing executable for engine')
        if not isinstance(value['smoke_task'], str) or not re.fullmatch('[a-zA-Z0-9_.-]+', value['smoke_task']):
            raise ValueError('configure one exact smoke task ID')
        return cls(workspace.resolve(), source, value, digest([entry, value]))
