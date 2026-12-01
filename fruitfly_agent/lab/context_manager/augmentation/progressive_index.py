"""Shared progressive context-index projection primitives for Skills and Memory."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable

from fruitfly_agent.core.context import ContextFrame, ContextTransform


@dataclass(frozen=True)
class MarkerBlockTransformer:
    """Idempotently replace a bounded marker-delimited block in system_prompt."""

    start_marker: str
    end_marker: str
    text: str
    max_chars: int | None = None
    directory: str = ''
    omitted_prefix: str = 'Read Index: '
    omitted_message: str = 'Index omitted: max_chars exceeded.'

    def transform(self, frame: ContextFrame) -> ContextTransform | None:
        prompt = frame.system_prompt
        removed = False
        while True:
            start = prompt.find(self.start_marker)
            end = prompt.find(self.end_marker, start + len(self.start_marker)) if start >= 0 else -1
            if end < 0:
                if start >= 0:
                    raise ValueError('incomplete marker directory projection')
                break
            prompt = prompt[:start] + prompt[end + len(self.end_marker):]
            removed = True
        if not removed and not self.text:
            return None
        prompt = prompt.rstrip()
        omitted = False
        if self.text:
            block = f'{self.start_marker}\n{self.text}\n{self.end_marker}'
            if self.max_chars is not None and len(block) > self.max_chars:
                omitted = True
                fallback = (self.omitted_prefix + self.directory) if self.directory else self.omitted_message
                block = f'{self.start_marker}\n{fallback}\n{self.end_marker}'
            prompt = f'{prompt}\n\n{block}' if prompt else block
        if prompt == frame.system_prompt:
            return None
        return ContextTransform(
            replace(frame, system_prompt=prompt),
            metadata={'catalog_omitted': omitted},
        )


def filter_entries_by_scope(
    entries: list[dict[str, Any]],
    *,
    scope_of: Callable[[dict[str, Any]], str],
    enabled_scopes: dict[str, bool],
) -> list[dict[str, Any]]:
    """Filter retained entries according to explicit scope toggles."""
    return [entry for entry in entries if enabled_scopes.get(scope_of(entry), False)]
