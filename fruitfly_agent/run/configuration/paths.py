"""Resolve daily CLI inputs without opening runtimes or personal state."""
from dataclasses import dataclass
from fruitfly_agent.run.storage.locations import ProjectIdentity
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
        root = self.personal_root / 'projects' / ('remote-' + identity)
        return type(self)(self.config, root, self.personal_root)

    @classmethod
    def resolve(cls, workspace: Path, explicit: str | None, *, personal_root: Path):
        personal_root = personal_root.resolve()
        identity = ProjectIdentity.local(workspace).identity
        workspace = workspace.resolve()
        state = personal_root / 'projects' / identity
        legacy_state = personal_root / 'workspaces' / identity
        legacy_memory = personal_root / 'memory' / 'workspaces' / identity
        def paths(config):
            return cls(config, state, personal_root, legacy_state, legacy_memory)
        if explicit is not None:
            path = (workspace / Path(explicit).expanduser()).resolve()
            if not path.is_file():
                raise ValueError(f'harness config not found: {path}')
            return paths(path)
        return paths(personal_root / 'config.yaml')
