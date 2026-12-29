"""Organizer method factory; keeps hosts free of concrete method branches."""
from __future__ import annotations

from typing import Any

from .instructions import OrganizerInstructions
from .methods.contrastive.algorithm import ContrastiveOrganizer
from .methods.direct.algorithm import DirectOrganizer
from .methods.layered.algorithm import LayeredOrganizer


def organizer_uses_tools(options: dict[str, Any] | None) -> bool:
    """Return False for single-shot tool-free organizer methods."""
    return (options or {}).get('method', 'layered') not in {'contrastive', 'direct'}


def create_organizer(config, artifacts, *, instructions=None, settings=None, runtime_factory=None, options=None):
    """Instantiate the configured organizer method through one owning contract."""
    method = (options or {}).get('method', 'layered')
    resolved_instructions = (
        instructions if isinstance(instructions, OrganizerInstructions)
        else OrganizerInstructions(**(instructions or {}))
    )
    if method == 'direct':
        return DirectOrganizer(
            config, artifacts, instructions=resolved_instructions, settings=settings, options=options,
        )
    if method == 'contrastive':
        return ContrastiveOrganizer(
            config, artifacts, instructions=resolved_instructions, settings=settings, options=options,
        )
    return LayeredOrganizer(
        config, artifacts, instructions=resolved_instructions, settings=settings,
        runtime_factory=runtime_factory, options=options,
    )
