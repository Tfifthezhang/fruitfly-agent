"""Public project list and display metadata."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ProjectEntry:
    identity: str
    name: str
    directory: str
    kind: str
    revision: str
    problem: str = ""


class Projects(Protocol):
    def entries(self) -> tuple[ProjectEntry, ...]: ...
    def rename(self, identity: str, name: str, revision: str) -> None: ...
