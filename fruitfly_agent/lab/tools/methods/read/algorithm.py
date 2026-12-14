"""Read bounded views of authorized files and registered resources."""
from __future__ import annotations

import base64
import codecs
import hashlib
import json
from typing import Callable

from fruitfly_agent.core.data_model import AgentToolResult, ImageBlock, TextBlock
from fruitfly_agent.core.data_model.media import MAX_IMAGE_BYTES, image_type, validate_image, decode_text_file
from fruitfly_agent.core.tool_runtime import AgentTool, ToolCallContext
from fruitfly_agent.core.tool_runtime.authorization import ToolPermission
from fruitfly_agent.lab.tools.presentation import file_call, text_result
from fruitfly_agent.lab.tools.truncate import DEFAULT_MAX_BYTES, truncate_head
from fruitfly_agent.runtime_spec.documents import parameter_default
from fruitfly_agent.lab.tools.media.detection import detect
from fruitfly_agent.lab.tools.media.previews import preview
from fruitfly_agent.lab.tools.media.sources import chunks, open_source
from .schema import READ_SCHEMA, validate


def _info(**values):
    return AgentToolResult(content=[TextBlock(text=json.dumps(values, ensure_ascii=False))], details=values)


async def _text(stream, ctx, identity, args):
    """Count the entire UTF-8 source but buffer at most a single output page."""
    chars = 'character_offset' in args or 'character_limit' in args
    start = args.get('character_offset', 0) if chars else max(0, (args.get('offset') or 1) - 1)
    limit = args.get('character_limit', 12000) if chars else args.get('limit')
    decoder = codecs.getincrementaldecoder("utf-8")()
    digest = hashlib.sha256()
    lines = count = 0
    page = ""
    async for data in chunks(stream, ctx.signal):
        if identity:
            digest.update(data)
        if b"\x00" in data:
            raise ValueError("unsupported binary/media file; use view=metadata or resource")
        block = decoder.decode(data)
        if chars:
            page += block[max(0, start-count):max(0, start+limit-count)]
        elif len(page) <= DEFAULT_MAX_BYTES:
            if lines >= start:
                page += block[:DEFAULT_MAX_BYTES + 1 - len(page)]
            elif lines + block.count("\n") >= start:
                tail = block.split("\n", start - lines)[-1]
                page += tail[:DEFAULT_MAX_BYTES + 1]
        lines += block.count("\n")
        count += len(block)
    decoder.decode(b"", final=True)
    if identity and "sha256:" + digest.hexdigest() != identity:
        raise ValueError("resource failed its content hash check")
    if chars:
        if start > count:
            raise ValueError("character offset exceeds source length")
        page = truncate_head(page).content
        end = start + len(page)
        if end < count:
            page += f"\n[Characters {start}–{end} of {count}. Use character_offset={end}, character_limit={limit} to continue.]"
        return AgentToolResult(content=[TextBlock(text=page)])
    total_lines = lines + 1
    if start >= total_lines:
        raise RuntimeError(f"Offset {start + 1} is beyond end of file ({total_lines} lines total)")
    all_lines = page.split("\n")
    selected = all_lines if limit is None else all_lines[:limit]
    truncation = truncate_head("\n".join(selected))
    output = truncation.content
    if truncation.truncated:
        end_line = start + truncation.output_lines
        next_offset = end_line + 1
        partial_line = truncation.output_lines > 0 and (
            output.split("\n")[-1] != selected[truncation.output_lines - 1]
        )
        if partial_line:
            output += (
                f"\n\n[Line {end_line} exceeds the byte limit and was clipped."
                " Use character_offset/character_limit to inspect omitted characters.]"
            )
        continuation = f" Use offset={next_offset} to continue." if end_line < total_lines else ""
        output += f"\n\n[Showing lines {start + 1}-{end_line} of {total_lines}.{continuation}]"
    elif limit is not None and start + limit < total_lines:
        next_offset = start + limit + 1
        output += f"\n\n[{total_lines - (start + limit)} more lines in file. Use offset={next_offset} to continue.]"
    return AgentToolResult(content=[TextBlock(text=output)])


async def _execute(ctx, register, resources, media, vision, frames, maximum):
    checked = validate(ctx.args)
    if not checked.is_ok:
        raise ValueError(checked.error)
    args = checked.unwrap()
    view = args.get("view")
    with open_source(ctx, resources, media) as (stream, size, identity):
        prefix = stream.read(4096)
        mime = detect(prefix)
        stream.seek(0)
        info = dict(mime=mime, size_bytes=size, detection="prefix")
        if identity:
            info.update(resource_id=identity, read_path=media.reference(identity))
        if view == "metadata":
            return _info(**info)
        if view == "resource":
            if media is None or media.streams is None:
                raise ValueError("host resource retention unavailable")
            if identity is None:
                if size > maximum:
                    raise ValueError(f"resource exceeds the {maximum} byte limit")
                identity = await media.streams.retain(chunks(stream, ctx.signal, expected=size),
                                                      mime, "tool:read", maximum)
                info.update(resource_id=identity, read_path=media.reference(identity),
                            size_bytes=media.streams.size(identity))
            return _info(**info)
        selected = any(k in args for k in ("start", "pages", "region"))
        if (selected or image_type(prefix)) and identity:
            digest = hashlib.sha256()
            async for chunk in chunks(stream, ctx.signal):
                digest.update(chunk)
            if "sha256:" + digest.hexdigest() != identity:
                raise ValueError("resource failed its content hash check")
            stream.seek(0)
        if selected:
            info["selection"] = {key: value for key, value in args.items() if key != "path"}
            result = _info(**info)
            result.content.extend(preview(stream, args, mime, frames, vision))
            return result
        if image_type(prefix):
            if len(args) > 1:
                raise ValueError("use a region instead of text pagination on an image")
            if not vision or size > MAX_IMAGE_BYTES:
                return _info(**info, preview="image input unavailable or too large; use a region or retain original")
            data = stream.read(MAX_IMAGE_BYTES + 1)
            mime = validate_image(data)
            resource = identity or (register(data, mime, 'tool:read') if register else None)
            return AgentToolResult(content=[
                TextBlock(text=f"Read image file [{mime}]"),
                ImageBlock(data=base64.b64encode(data).decode("ascii"), media_type=mime),
                *([TextBlock(text=f'Media resource: {resource}')] if resource else []),
            ])
        if mime.startswith(("audio/", "video/")) or mime in ("application/pdf", "application/ogg"):
            if (mime == "audio/wav" and len(prefix) < 44) or len(args) > 1:
                raise ValueError("unsupported binary/media file or selector; use view=metadata")
            return _info(**info)
        if not mime.startswith("text/") and prefix:
            decode_text_file(prefix)
        try:
            return await _text(stream, ctx, identity, args)
        except UnicodeDecodeError as exc:
            raise ValueError("file is not UTF-8 text; use view=metadata or resource") from exc


def create_read_tool(register_media: Callable[[bytes, str, str], str] | None = None, *,
                     resources=None, media=None, vision=True, default_preview_frames=None,
                     resource_max_bytes=None) -> AgentTool:
    frames = (parameter_default(__package__, "defaults.yaml", "settings.default_preview_frames")
              if default_preview_frames is None else default_preview_frames)
    maximum = (parameter_default(__package__, "defaults.yaml", "settings.resource_max_bytes")
               if resource_max_bytes is None else resource_max_bytes)
    if type(frames) is not int or not 1 <= frames <= 8 or type(maximum) is not int or not 1 <= maximum <= 2**31:
        raise ValueError("invalid preview or retention bound")

    async def execute(ctx: ToolCallContext):
        return await _execute(ctx, register_media, resources, media, vision, frames, maximum)

    return AgentTool(
        permission=ToolPermission("read", ("path",)),
        name="read",
        present_call=lambda args: file_call("read", args),
        present_result=lambda result: text_result("read", result),
        label="Read file",
        description=(
            parameter_default(__package__, 'defaults.yaml', 'instructions.description')
        ),
        parameters=READ_SCHEMA,
        validate_arguments=validate,
        execute=execute,
    )
