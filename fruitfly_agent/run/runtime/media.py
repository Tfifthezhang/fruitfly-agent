"""Read explicitly selected local images; remote paths remain tool-owned."""
from __future__ import annotations

from pathlib import Path
from dataclasses import replace
from inspect import isawaitable

from fruitfly_agent.core.data_model import ImageBlock, TextBlock, AudioBlock, VideoBlock, InlineMediaSource, ResourceMediaSource, encode_image_bytes
import base64
from fruitfly_agent.core.data_model.media import MAX_IMAGE_BYTES, image_bytes, validate_image


def load_attachment(path: str, *, workspace: Path, capabilities, attachment):
    source = workspace / Path(path).expanduser()
    if not source.is_file():
        raise ValueError("attachment must be a regular local file")
    with source.open("rb") as stream:
        return attachment(stream, source.stat().st_size, capabilities)


def load_image(path: str, *, workspace: Path) -> ImageBlock:
    source = Path(path).expanduser()
    if not source.is_absolute():
        source = workspace / source
    if not source.is_file():
        raise ValueError('attachment must be a regular local image file')
    with source.open('rb') as stream:
        data = stream.read(MAX_IMAGE_BYTES + 1)
    mime = validate_image(data)
    return encode_image_bytes(data, mime)


def retain_tool_media(config, media):
    """Use the existing result rewrite port for every tool, including MCP."""
    previous = config.after_tool_call

    async def retain(ctx, result):
        if previous is not None:
            rewritten = previous(ctx, result)
            if isawaitable(rewritten):
                rewritten = await rewritten
            if rewritten is not None:
                result = rewritten
        references = []
        content = []
        for block in result.content:
            if (isinstance(block, (AudioBlock, VideoBlock)) and isinstance(block.source, InlineMediaSource)
                    and block.source.size_bytes > 1024**2):
                resource = media.put(base64.b64decode(block.data, validate=True), block.media_type, "tool:" + ctx.name)
                block = type(block)(source=ResourceMediaSource(resource), media_type=block.media_type, metadata=block.metadata)
            content.append(block)
            if isinstance(block, ImageBlock):
                resource = media.put(image_bytes(block), block.media_type, 'tool:' + ctx.name)
                label = f'Media resource: {resource}'
                if not any(isinstance(b, TextBlock) and b.text == label for b in result.content):
                    references.append(TextBlock(label))
        return replace(result, content=[*content, *references])

    return replace(config, after_tool_call=retain)


def attach_resource(path: str, *, workspace: Path, media, view) -> str:
    """Retain one explicitly selected regular file without sending its bytes inline."""
    import mimetypes
    source = Path(path).expanduser()
    if not source.is_absolute():
        source = workspace / source
    if source.is_symlink() or not source.is_file():
        raise ValueError('select a regular local file')
    with source.open('rb') as stream:
        data = stream.read(MAX_IMAGE_BYTES + 1)
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f'select a file of 1..{MAX_IMAGE_BYTES} bytes')
    mime = mimetypes.guess_type(source.name)[0] or 'application/octet-stream'
    return view.reference(media.put(data, mime, 'user-resource'))
