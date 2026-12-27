"""Capture project guidance separately from its bounded prompt excerpt."""
from dataclasses import dataclass
from pathlib import Path

PROJECT_INSTRUCTIONS_FILENAME = 'AGENTS.md'
DEFAULT_INSTRUCTION_BYTES = 32 * 1024
# Match the per-file capture bound on SSH workspaces.
_MAX_SOURCE_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class ProjectInstructions:
    source: str
    excerpt: str
    notice: str = ''

    @property
    def prompt(self) -> str:
        if not self.notice:
            return self.source
        return (self.excerpt + '\n\n[' + self.notice +
                f' To continue if needed, read workspace AGENTS.md with character_offset={len(self.excerpt)}.]')


@dataclass(frozen=True)
class ProjectInstructionPolicy:
    max_bytes: int = DEFAULT_INSTRUCTION_BYTES
    strict: bool = False

    def __post_init__(self) -> None:
        if type(self.max_bytes) is not int or not 0 < self.max_bytes <= _MAX_SOURCE_BYTES:
            raise ValueError(f'AGENTS.md prompt budget must be between 1 and {_MAX_SOURCE_BYTES} bytes')
        if type(self.strict) is not bool:
            raise ValueError('strict project instructions must be boolean')

    def prepare(self, source: str) -> ProjectInstructions | None:
        if not source:
            return None
        data = source.encode('utf-8')
        if len(data) <= self.max_bytes:
            return ProjectInstructions(source, source)
        if self.strict:
            raise ValueError(f'AGENTS.md exceeds the {self.max_bytes} byte prompt budget in strict mode')

        # The entire source was validated. Only an incomplete final character can be dropped.
        prefix = data[:self.max_bytes].decode('utf-8', errors='ignore')
        for separator in ('\r\n\r\n', '\n\n', '\n'):
            before, boundary, _ = prefix.rpartition(separator)
            if boundary and before.strip():
                prefix = before + boundary
                break
        included = len(prefix.encode('utf-8'))
        notice = (f'AGENTS.md truncated in the prompt. Included {included} of {len(data)} bytes '
                  f'({len(data) - included} bytes omitted).')
        return ProjectInstructions(source, prefix, notice)


def load_project_instructions(workspace: Path) -> str:
    # Enumerate exact names even on case-insensitive filesystems.
    path = next((entry for entry in workspace.iterdir() if entry.name == PROJECT_INSTRUCTIONS_FILENAME), None)
    if path is None:
        return ''
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'{path} must be a regular file')
    with path.open('rb') as stream:
        data = stream.read(_MAX_SOURCE_BYTES + 1)
    return decode_project_instructions(data, str(path))


def decode_project_instructions(data: bytes, location: str = PROJECT_INSTRUCTIONS_FILENAME) -> str:
    if len(data) > _MAX_SOURCE_BYTES:
        raise ValueError(f'{location} exceeds the 10 MiB project source capture limit')
    try:
        text = data.decode('utf-8')
        return text if text.strip() else ''
    except UnicodeDecodeError as exc:
        raise ValueError(f'{location} must be UTF-8') from exc
