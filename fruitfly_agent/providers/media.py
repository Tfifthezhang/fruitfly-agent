"""Capability-aware projections; original Session facts are never changed."""
from __future__ import annotations

import base64
import io
import wave
from dataclasses import replace
from fruitfly_agent.core.errors import FatalError
from fruitfly_agent.core.data_model.messages import AudioBlock, VideoBlock, InputBlock, MediaBlock
from fruitfly_agent.core.data_model import InlineMediaSource, ResourceMediaSource, MediaCapabilities

from fruitfly_agent.core.data_model import AgentMessage, UserMessage, ToolResultMessage, ImageBlock, TextBlock
from fruitfly_agent.core.data_model.media import (UserContent, normalize_input, image_bytes,
    validate_image, MAX_IMAGES, MAX_MEDIA_BYTES)


class MediaInput:
    vision: bool | None = None
    resolve_media = None

    def bind_media(self, resolve):
        self.resolve_media = resolve

    def validate_input(self, content: UserContent) -> UserContent:
        content = normalize_input(content, vision=self.vision)
        if isinstance(content, list):
            caps = getattr(self, "media_capabilities", None)
            total = 0
            for block in content:
                if isinstance(block, ImageBlock):
                    total += len(image_bytes(block))
                if not isinstance(block, (VideoBlock, AudioBlock)):
                    continue
                if caps is None or not caps.accepts(block.media_type) or block.metadata is None:
                    raise ValueError("active model cannot receive this media")
                meta = block.metadata
                total += meta.size_bytes
                byte_limit = getattr(caps, "max_" + block.type + "_bytes")
                time_limit = getattr(caps, "max_" + block.type + "_seconds")
                if byte_limit and meta.size_bytes > byte_limit:
                    raise ValueError("media exceeds model byte limit")
                if time_limit and (meta.duration_seconds is None or meta.duration_seconds > time_limit):
                    raise ValueError("media exceeds model duration limit")
                if isinstance(block, AudioBlock) and block.media_type == "audio/wav":
                    _audio_size(block)
            if caps and caps.max_request_media_bytes and total > caps.max_request_media_bytes:
                raise ValueError("combined media exceed model limit")
        return content


def _audio_size(block: AudioBlock) -> int:
    if block.media_type != 'audio/wav' or len(block.data) > 4 * ((MAX_MEDIA_BYTES + 2) // 3):
        raise ValueError('invalid or oversized WAV')
    data = base64.b64decode(block.data, validate=True)
    try:
        with wave.open(io.BytesIO(data), 'rb') as source:
            count = source.getnframes()
            if count <= 0 or (block.metadata is None and count > 60 * source.getframerate()):
                raise ValueError('invalid WAV duration')
            if len(source.readframes(count)) != count * source.getsampwidth() * source.getnchannels():
                raise ValueError('incomplete WAV')
    except (EOFError, wave.Error) as exc:
        raise ValueError('invalid WAV') from exc
    return len(data)


def project_media(messages: list[AgentMessage], vision: bool | None, *, audio: bool = False,
                   capabilities: MediaCapabilities | None = None, resolve=None, measure=False) -> list[AgentMessage]:
    """Unknown direct adapters retain image support; catalog adapters declare it.

An incapable model gets an explicit observation instead of unreadable media.
Fresh user inputs are rejected separately before persistence. Historical media
remain available when a vision-capable model is selected again.
"""
    result: list[AgentMessage] = []
    remaining = min(MAX_MEDIA_BYTES, capabilities.max_request_media_bytes or MAX_MEDIA_BYTES) if capabilities else MAX_MEDIA_BYTES
    for message in messages:
        if isinstance(message, (UserMessage, ToolResultMessage)) and isinstance(message.content, list):
            content: list[InputBlock] = []
            count, size = 0, 0
            for block in message.content:
                if isinstance(block, MediaBlock) and block.source is not None:
                    kind = block.type
                    meta = block.metadata
                    try:
                        if meta is None:
                            raise ValueError
                        if capabilities is None or not capabilities.accepts(block.media_type):
                            if kind != "image" and not (kind == "audio" and audio and block.media_type == "audio/wav"):
                                raise ValueError
                            if capabilities is not None or (kind == "image" and vision is False):
                                raise ValueError
                        limit = getattr(capabilities, f"max_{kind}_bytes", None) or MAX_MEDIA_BYTES
                        seconds = getattr(capabilities, f"max_{kind}_seconds", None)
                        if meta.size_bytes > remaining:
                            raise FatalError("Combined media exceed request limit", details={"kind": "media_too_large"})
                        if meta.size_bytes > limit:
                            raise ValueError
                        if seconds and (meta.duration_seconds is None or meta.duration_seconds > seconds):
                            raise ValueError
                        if isinstance(block.source, ResourceMediaSource):
                            if resolve is None:
                                raise FatalError("No scoped media resolver", details={"kind": "media_resource_unavailable"})
                            if not measure:
                                try:
                                    raw = resolve(block, limit=min(remaining, limit))
                                except (OSError, ValueError) as exc:
                                    raise FatalError("Failed to verify a required media resource",
                                                     details={"kind": "media_integrity_error"}) from exc
                                inline = InlineMediaSource(base64.b64encode(raw).decode("ascii"))
                                block = type(block)(source=inline, media_type=block.media_type, metadata=meta)
                        remaining -= meta.size_bytes
                        if kind == "video" or (kind == "audio" and block.media_type != "audio/wav") or measure:
                            content.append(block)
                            continue
                    except (OSError, ValueError):
                        content.append(TextBlock(f"[{kind.capitalize()} was not supplied: unavailable or unsupported media.]"))
                        continue
                if isinstance(block, AudioBlock):
                    try:
                        if not audio:
                            raise ValueError('this model cannot receive audio')
                        audio_size = _audio_size(block)
                        if block.source is None:
                            if audio_size > remaining:
                                raise FatalError("Combined media exceed request limit", details={"kind": "media_too_large"})
                            remaining -= audio_size
                        size += audio_size
                        if size > MAX_MEDIA_BYTES:
                            raise ValueError('media exceeds per-message limit')
                        content.append(block)
                    except ValueError as exc:
                        content.append(TextBlock(f'[Audio was not supplied: {exc}.]'))
                    continue
                if not isinstance(block, ImageBlock) or vision is None:
                    content.append(block)
                    continue
                reason = ''
                if not vision:
                    reason = 'this model cannot view images'
                else:
                    try:
                        data = image_bytes(block)
                        if validate_image(data) != block.media_type:
                            raise ValueError('declared image type differs from its contents')
                        if count >= MAX_IMAGES or size + len(data) > MAX_MEDIA_BYTES:
                            raise ValueError('image result exceeds per-message media limits')
                        if block.source is None:
                            if len(data) > remaining:
                                raise FatalError("Combined media exceed request limit", details={"kind": "media_too_large"})
                            remaining -= len(data)
                        count += 1
                        size += len(data)
                    except ValueError as exc:
                        reason = str(exc)
                content.append(TextBlock(f'[Image {block.media_type} was not supplied: {reason}.]') if reason else block)
            result.append(replace(message, content=content))
        else:
            result.append(message)
    return result
