"""Pure host-owned project and Session locations; no content interpretation."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path


@dataclass(frozen=True)
class ProjectIdentity:
    identity: str
    directory: str
    kind: str = 'local'

    @classmethod
    def local(cls, directory: Path):
        path = directory.resolve()
        return cls(sha256(str(path).encode()).hexdigest(), str(path))


@dataclass(frozen=True)
class SessionLocations:
    transcript: Path

    @property
    def root(self) -> Path:
        return self.transcript.parent if self.transcript.name == 'session.jsonl' else self.transcript.with_suffix(self.transcript.suffix + '.data')

    @property
    def operations(self) -> Path:
        return self.root / 'operations'

    @property
    def work(self) -> Path:
        return self.root / 'work'

    @property
    def task(self) -> Path:
        return self.root / 'task'

    def child(self, identity: str):
        if not identity or Path(identity).name != identity or identity in {'.', '..'}:
            raise ValueError('invalid child Session identity')
        return type(self)(self.root / 'subagents' / identity / 'session.jsonl')


def record_project(root: Path, identity: ProjectIdentity) -> None:
    """Publish project identity once; existing records must identify the same project."""
    import json
    import os
    import tempfile
    value = {'id': identity.identity, 'directory': identity.directory, 'kind': identity.kind}
    target = root / 'project.json'
    if any(path.is_symlink() for path in (root, *root.parents)):
        raise ValueError('project state cannot traverse symlinks')
    if target.exists():
        if json.loads(target.read_text()) != value:
            raise ValueError('project state identity conflicts')
        return
    root.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=root)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if json.loads(target.read_text()) != value:
                raise ValueError('project state identity conflicts') from None
    finally:
        Path(temporary).unlink(missing_ok=True)
