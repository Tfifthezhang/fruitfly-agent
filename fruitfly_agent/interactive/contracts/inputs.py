"""Frontend input contract; terminal adapters need no runtime-layer imports."""
from __future__ import annotations

from fruitfly_agent.core.data_model import ImageBlock as ImageAttachment, MediaBlock as MediaAttachment, TextBlock
from fruitfly_agent.core.data_model.media import UserContent, normalize_input


def image_input(text: str, images: list[MediaAttachment]) -> UserContent:
    if not images:
        return normalize_input(text)
    blocks: list[TextBlock | MediaAttachment] = [TextBlock(text)] if text else []
    blocks.extend(images)
    return normalize_input(blocks)


__all__ = ['ImageAttachment', 'MediaAttachment', 'UserContent', 'normalize_input', 'image_input']
