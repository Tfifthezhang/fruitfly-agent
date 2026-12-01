"""Idempotent model-projection adapter for a runtime's scanned Skill catalog."""

from __future__ import annotations

from dataclasses import dataclass, field
from fruitfly_agent.runtime_spec.documents import parameter_default

from fruitfly_agent.core.context import ContextFrame, ContextTransform
from fruitfly_agent.lab.context_manager.augmentation.progressive_index import MarkerBlockTransformer

_START = "<!-- fruitfly:skill-catalog:start -->"
_END = "<!-- fruitfly:skill-catalog:end -->"


@dataclass(frozen=True)
class SkillCatalogTransformer:
    """Replace the catalog block without scanning files or changing messages.

    ``guidance`` is the catalog rendering injected at assembly time.
    An empty rendering removes a previously projected complete block.
    """

    guidance: str
    max_chars: int = field(default_factory=lambda: parameter_default(__package__, 'defaults.yaml', 'settings.max_chars'))
    directory: str = ''

    def __post_init__(self) -> None:
        if isinstance(self.max_chars, bool) or not isinstance(self.max_chars, int) or self.max_chars < 128:
            raise ValueError("max_chars must be an integer >= 128")
        if self.directory and len(f'{_START}\nRead Skills: {self.directory}\n{_END}') > self.max_chars:
            raise ValueError('max_chars cannot hold the complete Skill directory reference')

    def transform(self, frame: ContextFrame) -> ContextTransform | None:
        return MarkerBlockTransformer(
            _START,
            _END,
            self.guidance,
            max_chars=self.max_chars,
            directory=self.directory,
            omitted_prefix='Read Skills: ',
            omitted_message='Skill catalog omitted: max_chars exceeded.',
        ).transform(frame)


__all__ = ["SkillCatalogTransformer"]
