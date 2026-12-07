"""Prepared configuration inputs and the guarded publication boundary."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from fruitfly_agent.providers.specs import ModelSpec

from .resolution import HarnessSelection


@dataclass(frozen=True)
class PreparedConfiguration:
    """Frozen assembly inputs and a host-owned commit operation."""

    selection: HarnessSelection
    models: Mapping[str, ModelSpec]
    environment: Mapping[str, str] = field(repr=False)
    commit: Callable[[Callable[[], None]], None] = field(repr=False)
    destinations: tuple[Path, ...] = ()
