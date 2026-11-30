"""Copy verified legacy daily state into its owning workspace."""
from contextlib import suppress
from hashlib import sha256
import os
from pathlib import Path
import tempfile

from fruitfly_agent.core.session import Session
from fruitfly_agent.improvement.contracts.versions import canonical_json
from .artifacts import DataArtifactStore
from .retained_state import RetainedStateStore


def migrate_daily_workspace(paths):
    old, old_memory = paths.legacy_workspace_state, paths.legacy_memory_host
    if old is None or old_memory is None:
        return
    if not old.exists() and not old_memory.exists():
        return
    destination = paths.workspace_state / 'state'
    marker = destination / 'legacy-workspace.json'
    if marker.is_file():
        return
    for root in (old, old_memory, destination, old / 'artifacts', old / 'sessions',
                 old_memory / 'memory', old_memory / 'artifacts',
                 destination / 'artifacts', paths.workspace_memory_host / 'artifacts'):
        if any(path.is_symlink() for path in (root, *root.parents)):
            raise ValueError('workspace migration cannot use symlinked roots')
    conflicts = destination / 'migration-conflicts'
    for source_root, target_root in (
        (old / 'artifacts', destination / 'artifacts'),
        (old_memory / 'artifacts', paths.workspace_memory_host / 'artifacts'),
    ):
        source, target = DataArtifactStore(source_root), DataArtifactStore(target_root)
        for path in sorted(source_root.glob('*')):
            if len(path.name) == 64 and all(c in '0123456789abcdef' for c in path.name):
                target.put_bytes(source.read_bytes('sha256:' + path.name))
    checkpoint = old_memory / 'memory/state.json'
    if checkpoint.is_file():
        source = RetainedStateStore(checkpoint.parent, DataArtifactStore(old_memory / 'artifacts'))
        with source.maintenance_lease() as acquired:
            if not acquired:
                return
            state = source.read()
            _publish(paths.workspace_memory_host / 'memory/state.json',
                     canonical_json(state).encode(), conflicts)
    pending = False
    for path in sorted((old / 'sessions').glob('*.jsonl')):
        if path.is_symlink():
            raise ValueError('workspace migration cannot use symlinked sessions')
        state = Session.inspect(path)
        if state.locked:
            pending = True
            continue
        payload = path.read_bytes()
        if Session.inspect(path).locked or path.read_bytes() != payload:
            pending = True
            continue
        _publish(paths.workspace_state / 'sessions' / path.name, payload, conflicts)
    if not pending:
        _publish(marker, canonical_json({'source': str(old)}).encode(), conflicts)


def _publish(path: Path, data: bytes, conflicts: Path):
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError('workspace migration cannot use symlinked destinations')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, 'wb') as stream:
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            try:
                os.link(name, path)
            except FileExistsError:
                if path.is_symlink():
                    raise ValueError('workspace migration cannot use symlinked destinations') from None
                if path.read_bytes() != data:
                    if path.parent == conflicts:
                        raise ValueError('workspace migration backup conflict') from None
                    backup = conflicts / (sha256(data).hexdigest() + '-' + path.name)
                    _publish(backup, data, conflicts)
        finally:
            with suppress(FileNotFoundError):
                os.unlink(name)
