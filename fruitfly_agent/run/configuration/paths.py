"""Resolve daily CLI inputs without opening runtimes or personal state."""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path


@dataclass(frozen=True)
class DailyConfigurationPaths:
    config: Path
    workspace_state: Path
    personal_directory: Path | None = None
    legacy_workspace_state: Path | None = None
    legacy_memory_host: Path | None = None

    @property
    def models(self) -> Path:
        return self.config.with_name('models.yaml')

    @property
    def secrets(self) -> Path:
        return self.config.with_name('secrets.env')

    @property
    def personal_root(self) -> Path:
        return self.personal_directory or self.workspace_state.parents[1]

    @property
    def workspace_memory_host(self) -> Path:
        if self.personal_directory is not None:
            return self.workspace_state / 'state'
        return self.personal_root / 'memory' / 'workspaces' / self.workspace_state.name

    def remote(self, workspace: Path, identity: str):
        if len(identity) != 64 or any(character not in '0123456789abcdef' for character in identity):
            raise ValueError('invalid execution workspace identity')
        fallback = self.personal_root / 'state' / ('remote-' + identity)
        root = (fallback if fallback.is_dir() or self.workspace_state != workspace.resolve() / '.fruitfly'
                else self.workspace_state / 'remote' / identity)
        return type(self)(self.config, root, self.personal_root)

    @classmethod
    def resolve(cls, workspace: Path, explicit: str | None, *, personal_root: Path):
        personal_root = personal_root.resolve()
        identity = sha256(str(workspace.resolve()).encode('utf-8')).hexdigest()
        workspace = workspace.resolve()
        local_state = workspace / '.fruitfly'
        fallback = personal_root / 'state' / identity
        state = (fallback if fallback.is_dir() or not os.access(
            local_state if local_state.exists() else workspace, os.W_OK) else local_state)
        if state == local_state and local_state.is_symlink():
            raise ValueError('workspace state cannot use a symlink')
        legacy_state = personal_root / 'workspaces' / identity
        legacy_memory = personal_root / 'memory' / 'workspaces' / identity
        def paths(config):
            return cls(config, state, personal_root, legacy_state, legacy_memory)
        if explicit is not None:
            path = (workspace / Path(explicit).expanduser()).resolve()
            if not path.is_file():
                raise ValueError(f'harness config not found: {path}')
            return paths(path)
        project = paths(workspace / '.fruitfly/config.yaml')
        if project.config.exists() or project.config.is_symlink():
            return project
        personal = paths(personal_root / 'config.yaml')
        if personal.config.exists() or personal.config.is_symlink():
            return personal
        # An installed catalog can bootstrap a profile without a saved config.
        if project.models.is_file() or project.secrets.is_file():
            return project
        return personal
