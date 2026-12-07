"""Revisioned configuration state accepted from completed form operations."""
from dataclasses import dataclass, field

from fruitfly_agent.runtime_spec.profiles import HarnessConfig


@dataclass
class ConfigurationDraft:
    config: HarnessConfig
    selected: str
    revision: int = field(default=0, init=False)

    def update(self, config: HarnessConfig, *, selected: str | None = None) -> None:
        """Advance the revision even if a later edit restores a previous value."""
        if selected is not None:
            config.select(selected)
            self.selected = selected
        self.config = config
        self.revision += 1
