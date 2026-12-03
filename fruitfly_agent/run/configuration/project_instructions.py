"""Capture the exact local project instructions file for a runtime."""
from pathlib import Path

PROJECT_INSTRUCTIONS_FILENAME = 'AGENTS.md'
_MAX_BYTES = 32 * 1024


def load_project_instructions(workspace: Path) -> str:
    # Enumerate exact names even on case-insensitive filesystems.
    path = next((entry for entry in workspace.iterdir() if entry.name == PROJECT_INSTRUCTIONS_FILENAME), None)
    if path is None:
        return ''
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'{path} must be a regular file')
    with path.open('rb') as stream:
        data = stream.read(_MAX_BYTES + 1)
    return decode_project_instructions(data, str(path))


def decode_project_instructions(data: bytes, location: str = PROJECT_INSTRUCTIONS_FILENAME) -> str:
    if len(data) > _MAX_BYTES:
        raise ValueError(f'{location} exceeds the 32 KiB project instructions limit')
    try:
        text = data.decode('utf-8')
        return text if text.strip() else ''
    except UnicodeDecodeError as exc:
        raise ValueError(f'{location} must be UTF-8') from exc
