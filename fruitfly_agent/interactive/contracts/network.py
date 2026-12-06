"""Narrow interaction contract for the centralized network editor."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from .configuration import ConfigurationActionResult


@runtime_checkable
class NetworkConfiguration(Protocol):
    def network_document(self) -> dict: ...
    def network_rows(self) -> tuple[NetworkService, ...]: ...
    def network_targets(self) -> dict[str, tuple[str, ...]]: ...
    def stage_network(self, document: dict, secrets: Mapping[str, str] | None = None) -> ConfigurationActionResult: ...
    def check_network(self, connection: str) -> ConfigurationActionResult: ...


@dataclass(frozen=True)
class NetworkService:
    """One toggle controls all routes for a displayed service."""

    label: str
    group: str
    namespace: str
    keys: tuple[str, ...]
