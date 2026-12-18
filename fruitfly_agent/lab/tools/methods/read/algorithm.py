"""Read bounded views of authorized files and registered resources."""
from __future__ import annotations

import base64
import codecs
import hashlib
import io
import json
from typing import Callable

from fruitfly_agent.core.data_model import AudioBlock, AgentToolResult, ImageBlock, TextBlock
from fruitfly_agent.core.data_model.media import MAX_IMAGE_BYTES, MAX_MEDIA_BYTES, image_type, validate_image, decode_text_file
from fruitfly_agent.core.tool_runtime import AgentTool, ToolCallContext
from fruitfly_agent.core.tool_runtime.authorization import ToolPermission
from fruitfly_agent.lab.tools.presentation import file_call, text_result
from fruitfly_agent.lab.tools.truncate import DEFAULT_MAX_BYTES, truncate_head
from fruitfly_agent.runtime_spec.documents import parameter_default
from fruitfly_agent.lab.tools.media.detection import detect
from fruitfly_agent.lab.tools.media.previews import preview
from fruitfly_agent.lab.tools.media.sources import chunks, open_source
from fruitfly_agent.lab.tools.media.native import original_mp4
from fruitfly_agent.lab.tools.media.video import clip_mp4
from fruitfly_agent.lab.tools.media.audio import original_audio
from fruitfly_agent.lab.tools.resources import is_resource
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


async def _execute(ctx, register, resources, media, vision, audio, frames, maximum, capabilities):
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
        args = {k: v for k, v in args.items() if k != "view"}
        timed = mime.startswith(("audio/", "video/")) or mime == "application/ogg"
        if view in ("native", "preview") and not (timed or image_type(prefix)):
            raise ValueError("media view requires a supported media file")
        if timed and len(args) == 1 and view != "preview" and capabilities and mime in ("audio/mp4", "video/mp4", "audio/wav", "audio/mpeg"):
            if not identity and is_resource(args["path"]):
                raise ValueError("resource owner does not grant original media export")
            authorize = getattr(ctx.env, "authorize_original", None)
            if authorize and not identity and (capabilities.accepts(mime) or mime in ("video/mp4", "audio/mp4")
                                                and (capabilities.audio_types or capabilities.video_types)):
                await authorize(ctx.tool_call_id, args["path"], ctx.signal)
            writer = register or getattr(media, "writer", None)
            try:
                if mime in ("audio/wav", "audio/mpeg"):
                    block = original_audio(stream, size, mime, identity, capabilities, writer)
                else:
                    block = original_mp4(stream, size, identity, capabilities, writer)
            except ValueError as exc:
                if view == "native" or identity:
                    raise
                if size <= MAX_MEDIA_BYTES:
                    return _info(**info, limitation=str(exc))
                block = None
            if block is None and view == "native" and size > MAX_MEDIA_BYTES:
                raise ValueError("whole recording exceeds byte limit, select an interval")
            if block is not None:
                info.update(mime=block.media_type, detection="container", representation="native",
                            modality=block.type, source_media_type=block.media_type, supplied_media_type=block.media_type,
                            complete=True, transcoded=False,
                            duration_seconds=block.metadata.duration_seconds, has_audio=block.metadata.has_audio)
                if block.source.kind == "resource":
                    info["resource_id"] = block.source.resource_id
                    if media and media.streams:
                        info["read_path"] = media.reference(block.source.resource_id)
                result = _info(**info)
                result.content.append(block)
                return result
            stream.seek(0)
        native_video = (capabilities and capabilities.accepts("video/mp4") and mime.startswith("video/")
                        and "fps" not in args and view != "preview")
        if native_video and len(args) == 1:
            args.update(start=0, end=60)
        if timed and not native_video and view == "native" and (not audio or mime.startswith("video/")):
            raise ValueError("native media unavailable for this selection")
        if timed and len(args) == 1 and (view == "preview" or (audio and (mime.startswith("audio/") or mime == "application/ogg"))
                or (mime.startswith("video/") and (vision or audio))):
            args.update(start=0, end=60)
        if view == "native" and image_type(prefix) and not vision:
            raise ValueError("native image unavailable")
        selected = any(k in args for k in ("start", "region"))
        if (selected or image_type(prefix)) and identity:
            digest = hashlib.sha256()
            async for chunk in chunks(stream, ctx.signal):
                digest.update(chunk)
            if "sha256:" + digest.hexdigest() != identity:
                raise ValueError("resource failed its content hash check")
            stream.seek(0)
        if native_video and "start" in args:
            try:
                raw, duration, end = clip_mp4(stream, mime, args["start"], args["end"])
                writer = register if not is_resource(args["path"]) or identity else None
                block = original_mp4(io.BytesIO(raw), len(raw), None, capabilities, writer)
                if not block or block.type != "video":
                    raise ValueError("video encoding unavailable")
                info.update(modality="video", representation="native", source_media_type=mime,
                            supplied_media_type=block.media_type, transcoded=True,
                            has_audio=block.metadata.has_audio, source_duration_seconds=duration,
                            duration_seconds=block.metadata.duration_seconds, interval=[args["start"], end],
                            complete=bool(duration and not args["start"] and end >= duration))
                if duration and duration > end:
                    info.update(remaining_seconds=duration-end, next_read=dict(path=args["path"], start=end, end=min(duration, end+60)))
                if block.source.kind == "resource":
                    info["clip_resource_id"] = block.source.resource_id
                    if media and media.streams:
                        info["read_path"] = media.reference(block.source.resource_id)
                result = _info(**info)
                result.content.append(block)
                return result
            except (ImportError, ValueError, OSError) as exc:
                if view == "native":
                    raise ValueError("native video selection unavailable, choose a shorter interval or preview") from exc
                info["limitation"] = "Native video unavailable, preview only."
                stream.seek(0)
        if selected:
            info["selection"] = {key: value for key, value in args.items() if key != "path"}
            parts = preview(stream, args, mime, frames, vision, audio=audio)
            info["representation"] = "preview" if mime.startswith("video/") or view == "preview" else "selection"
            info["source_media_type"] = mime
            info["supplied_modalities"] = sorted({b.type for b in parts if b.type != "text"})
            if view == "native" and not info["supplied_modalities"]:
                raise ValueError("no native media could be supplied")
            for part in parts:
                if isinstance(part, AudioBlock):
                    info.update(supplied_media_type=part.media_type, transcoded=mime != part.media_type)
                    if part.metadata:
                        actual_end = args["start"] + part.metadata.duration_seconds
                        info.update(interval=[args["start"], actual_end], duration_seconds=part.metadata.duration_seconds)
                        if actual_end >= args["end"]:
                            info["next_if_more"] = dict(path=args["path"], start=actual_end, end=actual_end+60)
                    if register and not (is_resource(args["path"]) and not identity):
                        info["clip_resource_id"] = register(base64.b64decode(part.data, validate=True), part.media_type, "tool:read")
            result = _info(**info)
            result.content.extend(parts)
            return result
        if image_type(prefix):
            if len(args) > 1:
                raise ValueError("use a region instead of text pagination on an image")
            if not vision or size > MAX_IMAGE_BYTES:
                if view == "native":
                    raise ValueError("native image is unavailable or too large, select a region")
                return _info(**info, preview="image input unavailable or too large; use a region or retain original")
            data = stream.read(MAX_IMAGE_BYTES + 1)
            mime = validate_image(data)
            resource = identity or (register(data, mime, 'tool:read') if register else None)
            return AgentToolResult(content=[
                TextBlock(text=f"Read image file [{mime}]"),
                ImageBlock(data=base64.b64encode(data).decode("ascii"), media_type=mime),
                *([TextBlock(text=f'Media resource: {resource}')] if resource else []),
            ])
        if mime.startswith(("audio/", "video/")) or mime == "application/ogg":
            if (mime == "audio/wav" and len(prefix) < 44) or len(args) > 1:
                raise ValueError("unsupported binary/media file or selector; use view=metadata")
            if mime.startswith("audio/") or mime == "application/ogg":
                info["preview"] = ("Use start=0, end=60 to receive the first audio clip, then continue in windows."
                                   if audio else "Audio input disabled. Timed reads only report sample counts.")
            return _info(**info)
        if not mime.startswith("text/") and prefix:
            decode_text_file(prefix)
        try:
            return await _text(stream, ctx, identity, args)
        except UnicodeDecodeError as exc:
            raise ValueError("file is not UTF-8 text; use view=metadata or resource") from exc


def create_read_tool(register_media: Callable[[bytes, str, str], str] | None = None, *,
                     resources=None, media=None, vision=True, audio=False, default_preview_frames=None,
                     resource_max_bytes=None, media_capabilities=None) -> AgentTool:
    frames = (parameter_default(__package__, "defaults.yaml", "settings.default_preview_frames")
              if default_preview_frames is None else default_preview_frames)
    maximum = (parameter_default(__package__, "defaults.yaml", "settings.resource_max_bytes")
               if resource_max_bytes is None else resource_max_bytes)
    if type(frames) is not int or not 1 <= frames <= 8 or type(maximum) is not int or not 1 <= maximum <= 2**31:
        raise ValueError("invalid preview or retention bound")

    if media_capabilities is not None:
        vision = media_capabilities.supports("image")
        audio = media_capabilities.accepts("audio/wav")

    async def execute(ctx: ToolCallContext):
        return await _execute(ctx, register_media, resources, media, vision, audio, frames, maximum, media_capabilities)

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
