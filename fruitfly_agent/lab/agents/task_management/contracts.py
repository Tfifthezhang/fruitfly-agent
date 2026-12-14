"""Structural ports. Storage and UI are supplied by the host."""
from dataclasses import dataclass
from typing import Callable, Protocol


class TaskStateStore(Protocol):
    def read(self, revision: int | None = None) -> dict | None: ...
    def commit(self, state: dict, expected: int) -> None: ...


class TaskReadView(Protocol):
    def snapshot(self) -> dict: ...
    def history(self, limit: int = 20) -> list[dict]: ...


class TaskControl(Protocol):
    def control(self, action: str, item_id: str, expected: int) -> dict: ...


@dataclass(frozen=True)
class ProgressActions:
    snapshot: Callable[[], dict]
    history: Callable[..., list[dict]]
    control: Callable[[str, str, int], dict]


@dataclass(frozen=True)
class ReviewPort:
    bind: Callable
    check: Callable
    active: Callable[[], bool]
    materials: Callable
    text: Callable
    bind_revision: Callable
    advance_revision: Callable
