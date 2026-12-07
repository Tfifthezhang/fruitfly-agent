"""Offline startup presentation and explicit launch choices."""
from dataclasses import dataclass
from typing import Literal


StartupAction = Literal['start', 'configure', 'exit', 'directory', 'start_saved', 'reload']


@dataclass(frozen=True)
class StartupSnapshot:
    model: str
    environment: str
    session: str
    ready: bool
    warnings: tuple[str, ...] = ()
    configuration_path: str = ""
    working_directory: str = ""
    remote_execution: bool = False
    save_before_start: bool = False
    saved_model: str = ""
    reload_available: bool = False


@dataclass(frozen=True)
class ConfigurationEditResult:
    """A completed offline edit; saving never implies starting resources."""

    saved: bool = False
