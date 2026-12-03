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
        memory_source = RetainedStateStore(checkpoint.parent, DataArtifactStore(old_memory / 'artifacts'))
        with memory_source.maintenance_lease() as acquired:
            if not acquired:
                return
            state = memory_source.read()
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


def migrate_project(workspace: Path, personal_root: Path, *, apply: bool = False, include_configuration: bool = False):
    """Preview or copy closed project Sessions and immutable bytes, preserving sources."""
    from .locations import ProjectIdentity
    from .locations import SessionLocations
    workspace, personal_root = workspace.resolve(), personal_root.resolve()
    source = workspace / '.fruitfly'
    destination = personal_root / 'projects' / ProjectIdentity.local(workspace).identity
    copies = []
    if include_configuration:
        for name in ('config.yaml', 'default-config.yaml', 'models.yaml',
                     'subscriptions.yaml', 'secrets.env', 'mcp.yaml'):
            path = source / name
            if path.is_file():
                copies.append((path, personal_root / name, path.read_bytes()))
        for path in sorted((source / 'components').rglob('*')):
            if path.is_file():
                copies.append((path, personal_root / 'components' / path.relative_to(source / 'components'), path.read_bytes()))
    for directory in ('artifacts', 'state/artifacts'):
        store = DataArtifactStore(source / directory)
        for path in sorted(store.root.glob('*')):
            if len(path.name) != 64:
                continue
            data = store.read_bytes('sha256:' + path.name)
            copies.append((path, destination / 'artifacts' / path.name, data))
    sessions = list((source / 'sessions').glob('*.jsonl'))
    if (source / 'session.jsonl').is_file():
        sessions.append(source / 'session.jsonl')
    for path in sorted(sessions):
        if path.is_symlink():
            raise ValueError('migration source cannot be a symlink')
        snapshot = Session.inspect(path)
        if snapshot.locked:
            raise ValueError('close the Session before migration: ' + path.name)
        snapshot.canonical_messages()
        target = destination / 'sessions' / path.stem / 'session.jsonl'
        copies.append((path, target, path.read_bytes()))
        locations = SessionLocations(target)
        for suffix, root in (('.operations', locations.operations), ('.work', locations.work),
                             ('.subagents', locations.root / 'subagents'),
                             ('.artifacts', locations.root / 'artifacts')):
            for child in sorted(path.with_name(path.name + suffix).rglob('*')):
                if child.is_symlink():
                    raise ValueError('migration source cannot be a symlink')
                if child.is_file() and not child.name.endswith('.lock'):
                    if child.name == 'session.jsonl' and Session.inspect(child).locked:
                        raise ValueError('close child Sessions before migration: ' + str(child))
                    copies.append((child, root / child.relative_to(path.with_name(path.name + suffix)), child.read_bytes()))
    guards = {original: original.read_bytes() for original, _, _ in copies}
    from fruitfly_agent.lab.catalog import builtin_catalog, configuration_surfaces
    surfaces = configuration_surfaces(builtin_catalog())
    content_scopes = [(source, destination, source)]
    if include_configuration:
        content_scopes.append((personal_root, personal_root, personal_root))
    for legacy_root, state_root, content_root in content_scopes:
        checkpoints = set((legacy_root / 'retained').glob('*/state.json'))
        checkpoints.update(path for path in (
            legacy_root / 'memory/state.json', legacy_root / 'skills/state.json',
            legacy_root / 'state/memory/state.json', legacy_root / 'state/skills/state.json',
        ) if path.is_file())
        artifacts = DataArtifactStore(legacy_root / 'artifacts', legacy_root=legacy_root / 'state/artifacts')
        if legacy_root == personal_root:
            for path in sorted((legacy_root / 'artifacts').glob('*')):
                if len(path.name) == 64:
                    data = artifacts.read_bytes('sha256:' + path.name)
                    copies.append((path, personal_root / 'state/artifacts' / path.name, data))
                    guards[path] = path.read_bytes()
        for checkpoint in sorted(checkpoints):
            if checkpoint.is_symlink() or not checkpoint.is_file():
                raise ValueError('retained checkpoint must be a regular file')
            before = checkpoint.read_bytes()
            retained = RetainedStateStore(checkpoint.parent, artifacts)
            if any(value.get('status') not in {'completed', 'discarded'}
                   for value in retained.read()['operations'].values()):
                raise ValueError('resolve retained operations before migration: ' + str(checkpoint))
            state = retained.read()
            guards[checkpoint] = before
            if checkpoint.read_bytes() != before:
                raise ValueError('retained source changed during migration')
            for key, reference in state['libraries'].items():
                if key not in surfaces:
                    if key == 'memory-file-index':
                        continue
                    raise ValueError('retained source has no registered owner: ' + key)
                surface = surfaces[key][1]
                if surface.materialize_content is None or surface.content_directory is None:
                    raise ValueError('retained owner cannot materialize portable source: ' + key)
                documents = artifacts.read_text(reference)
                surface.normalize({'content': {'documents': documents}})
                for relative, data in surface.materialize_content(documents, artifacts.read_bytes).items():
                    path = Path(relative)
                    if path.is_absolute() or '..' in path.parts:
                        raise ValueError('retained content output must be relative')
                    copies.append((checkpoint, content_root / surface.content_directory / path, data))
                target = state_root / 'state' / surface.content_directory / 'state.json'
                if target != checkpoint:
                    copies.append((checkpoint, target, before))
    destinations: dict[Path, bytes] = {}
    for _, target, data in copies:
        if target in destinations and destinations[target] != data:
            raise ValueError('retained migration sources conflict: ' + str(target))
        destinations[target] = data
    for original, target, data in copies:
        if any(parent.is_symlink() for parent in (original, *original.parents, target, *target.parents)):
            raise ValueError('migration cannot traverse symlinks')
        if target.exists() and target.read_bytes() != data:
            raise ValueError('migration destination conflicts: ' + str(target))
    if apply:
        for original, target, data in copies:
            if original.read_bytes() != guards[original]:
                raise ValueError('migration source changed: ' + str(original))
            _publish(target, data, destination / 'state/migration-conflicts')
            if target.read_bytes() != data:
                raise ValueError('migration destination changed before publication: ' + str(target))
        from .locations import record_project
        record_project(destination, ProjectIdentity.local(workspace))
        receipt = canonical_json({'schema_version': 1, 'source': str(source),
            'files': [{'path': str(target), 'sha256': sha256(data).hexdigest()}
                      for target, data in sorted(destinations.items())]})
        _publish(destination / 'state/migration.json', receipt.encode(), destination / 'state/migration-conflicts')
    return {'project': str(workspace), 'destination': str(destination),
            'files': len(copies), 'status': 'copied' if apply else 'preview'}


def main():
    import argparse
    import json
    parser = argparse.ArgumentParser(description='Preview or copy project runtime records without deleting source files.')
    parser.add_argument('--cwd', type=Path, default=Path.cwd())
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--include-configuration', action='store_true',
                        help='also copy project settings and credentials; reject conflicting personal files')
    args = parser.parse_args()
    try:
        print(json.dumps(migrate_project(args.cwd, Path.home() / '.fruitfly', apply=args.apply,
                                         include_configuration=args.include_configuration)))
    except (OSError, ValueError) as exc:
        parser.exit(2, 'error: ' + str(exc) + '\n')


if __name__ == '__main__':
    main()
