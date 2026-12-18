"""Serializable messages, content blocks, usage, and operation results.

Serialization contract: every message type round-trips through
``to_dict`` / ``from_dict`` exactly. This is the session-log format.
"""

from __future__ import annotations

import base64
from copy import deepcopy
import json
from dataclasses import asdict, dataclass, field
from .media_capabilities import MediaSource, InlineMediaSource, ResourceMediaSource, MediaMetadata, check_mime
from typing import Any, Literal

# ---------------------------------------------------------------------------
# Content blocks
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TextBlock:
    text: str
    type: str = "text"

    def to_dict(self) -> dict[str, Any]:
        return {"type": "text", "text": self.text}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "TextBlock":
        return cls(text=str(d.get("text") or ""))


@dataclass(frozen=True)
class ThinkingBlock:
    thinking: str
    type: str = "thinking"

    def to_dict(self) -> dict[str, Any]:
        return {"type": "thinking", "thinking": self.thinking}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ThinkingBlock":
        return cls(thinking=str(d.get("thinking") or ""))


@dataclass(frozen=True)
class ToolCallBlock:
    id: str
    name: str
    input: dict[str, Any]
    type: str = "toolCall"

    def to_dict(self) -> dict[str, Any]:
        return {"type": "toolCall", "id": self.id, "name": self.name, "input": self.input}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ToolCallBlock":
        raw = d.get("input") or {}
        return cls(
            id=str(d.get("id") or ""),
            name=str(d.get("name") or ""),
            input=raw if isinstance(raw, dict) else {},
        )


@dataclass(frozen=True)
class _Media:
    data: str = field(default="", repr=False)
    media_type: str = ""
    metadata: MediaMetadata | None = None
    source: MediaSource | None = field(default=None, kw_only=True)

    def __post_init__(self):
        if isinstance(self.data, MediaSource):
            if self.source is not None:
                raise ValueError("duplicate media source")
            object.__setattr__(self, "source", self.data)
            object.__setattr__(self, "data", "")
        if self.source is None and self.metadata is None and self.type != "video":
            # Historical flat records are validated at the adapter boundary.
            if not isinstance(self.data, str) or not isinstance(self.media_type, str):
                raise ValueError("invalid historical media")
            return
        if not isinstance(self.source, MediaSource) or not isinstance(self.metadata, MediaMetadata):
            raise ValueError("media requires source and metadata")
        check_mime(self.media_type, self.type)
        meta = self.metadata
        if self.data != "":
            raise ValueError("duplicate media data")
        if isinstance(self.source, InlineMediaSource):
            if self.source.size_bytes != meta.size_bytes:
                raise ValueError("media size mismatch")
            if self.type == "image" and meta.size_bytes > 10 * 1024**2:
                raise ValueError("image exceeds 10 MiB")
            object.__setattr__(self, "data", self.source.data)
        if self.type != "video" and meta.has_audio is not None:
            raise ValueError("has_audio requires video")
        if self.type == "audio" and (meta.width or meta.height):
            raise ValueError("audio cannot have dimensions")
        if self.type == "image" and (meta.duration_seconds or meta.sample_rate or meta.channels):
            raise ValueError("invalid image metadata")

    def to_dict(self):
        record = {"type": self.type, "media_type": self.media_type}
        if self.source is None:
            return dict(record, data=self.data)
        return dict(record, source=asdict(self.source), metadata=asdict(self.metadata))

    @classmethod
    def from_dict(cls, d):
        if set(d) == {"type", "media_type", "data"} and cls is not VideoBlock:
            return cls(d["data"], d["media_type"])
        if set(d) != {"type", "media_type", "source", "metadata"}:
            raise ValueError("invalid media record")
        source = d["source"]
        if not isinstance(source, dict) or source.get("kind") not in ("inline", "resource"):
            raise ValueError("invalid media source")
        factory = InlineMediaSource if source["kind"] == "inline" else ResourceMediaSource
        try:
            return cls(source=factory(**source), media_type=d["media_type"], metadata=MediaMetadata(**d["metadata"]))
        except TypeError:
            raise ValueError("invalid media fields") from None


@dataclass(frozen=True)
class ImageBlock(_Media):
    type: Literal["image"] = field(default="image", init=False)


@dataclass(frozen=True)
class AudioBlock(_Media):
    media_type: str = "audio/wav"
    type: Literal["audio"] = field(default="audio", init=False)


@dataclass(frozen=True)
class VideoBlock(_Media):
    type: Literal["video"] = field(default="video", init=False)


MediaBlock = ImageBlock | AudioBlock | VideoBlock
InputBlock = TextBlock | MediaBlock
ContentBlock = InputBlock | ThinkingBlock | ToolCallBlock


def block_from_dict(d: dict[str, Any]) -> ContentBlock:
    t = str(d.get("type") or "")
    if t == "text":
        return TextBlock.from_dict(d)
    if t == "thinking":
        return ThinkingBlock.from_dict(d)
    if t == "toolCall":
        return ToolCallBlock.from_dict(d)
    if t == "audio":
        return AudioBlock.from_dict(d)
    if t == "video":
        return VideoBlock.from_dict(d)
    if t == "image":
        return ImageBlock.from_dict(d)
    if "source" in d or "data" in d or "metadata" in d:
        raise ValueError("unrecognized media record")
    return TextBlock(text=str(d))


# ---------------------------------------------------------------------------
# Usage / stop reason
# ---------------------------------------------------------------------------

StopReason = Literal["pending", "stop", "length", "toolUse", "error", "aborted"]


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    reasoning_tokens: int | None = None

    def __post_init__(self) -> None:
        if self.reasoning_tokens is not None and (type(self.reasoning_tokens) is not int or self.reasoning_tokens < 0):
            raise ValueError('reasoning tokens must be a nonnegative integer or unknown')

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def to_dict(self) -> dict[str, Any]:
        result = {
            "inputTokens": self.input_tokens,
            "outputTokens": self.output_tokens,
            "cacheReadTokens": self.cache_read_tokens,
            "cacheCreationTokens": self.cache_creation_tokens,
        }
        if self.reasoning_tokens is not None:
            result['reasoningTokens'] = self.reasoning_tokens
        return result

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "Usage":
        d = d or {}
        return cls(
            input_tokens=int(d.get("inputTokens") or d.get("input_tokens") or 0),
            output_tokens=int(d.get("outputTokens") or d.get("output_tokens") or 0),
            cache_read_tokens=int(d.get("cacheReadTokens") or d.get("cache_read_tokens") or 0),
            cache_creation_tokens=int(
                d.get("cacheCreationTokens") or d.get("cache_creation_tokens") or 0
            ),
            reasoning_tokens=d.get('reasoningTokens', d.get('reasoning_tokens')),
        )


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

#: Custom message kinds used by the harness (converted at the LLM boundary).
CUSTOM_KIND_COMPACTION = "compactionSummary"
CUSTOM_KIND_BRANCH = "branchSummary"


@dataclass(frozen=True)
class UserMessage:
    content: str | list[InputBlock]
    timestamp: float = 0.0
    role: str = "user"

    def __post_init__(self):
        if not isinstance(self.content, str) and any(not isinstance(b, InputBlock) for b in self.content):
            raise ValueError("invalid user content")

    def to_dict(self) -> dict[str, Any]:
        if isinstance(self.content, str):
            content: Any = self.content
        else:
            content = [b.to_dict() for b in self.content]
        return {"role": "user", "content": content, "timestamp": self.timestamp}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "UserMessage":
        content = d.get("content")
        if isinstance(content, str):
            return cls(content=content, timestamp=float(d.get("timestamp") or 0))
        blocks = [block_from_dict(b) for b in (content or []) if isinstance(b, dict)]
        if any(not isinstance(b, InputBlock) for b in blocks):
            raise ValueError("invalid user content")
        kept = [b for b in blocks if isinstance(b, InputBlock)]
        return cls(content=kept, timestamp=float(d.get("timestamp") or 0))


@dataclass(frozen=True)
class AssistantMessage:
    content: list[TextBlock | ThinkingBlock | ToolCallBlock] = field(default_factory=list)
    stop_reason: StopReason = "pending"
    usage: Usage | None = None
    timestamp: float = 0.0
    role: str = "assistant"
    provider_state: dict[str, Any] | None = field(default=None, repr=False)
    continue_turn: bool = False

    def __post_init__(self) -> None:
        if any(isinstance(b, MediaBlock) for b in self.content):
            raise ValueError("assistant cannot supply media")
        if type(self.continue_turn) is not bool:
            raise ValueError('continue_turn must be boolean')
        if self.provider_state is not None:
            if not isinstance(self.provider_state, dict):
                raise ValueError('provider state must be a JSON mapping')
            try:
                json.dumps(self.provider_state, allow_nan=False)
            except (ValueError, TypeError) as exc:
                raise ValueError('provider state requires finite JSON values') from exc
            object.__setattr__(self, 'provider_state', deepcopy(self.provider_state))

    @property
    def tool_calls(self) -> list[ToolCallBlock]:
        return [b for b in self.content if isinstance(b, ToolCallBlock)]

    @property
    def text(self) -> str:
        return "".join(b.text for b in self.content if isinstance(b, TextBlock))

    def to_dict(self) -> dict[str, Any]:
        result = {
            "role": "assistant",
            "content": [b.to_dict() for b in self.content],
            "stopReason": self.stop_reason,
            "usage": self.usage.to_dict() if self.usage is not None else None,
            "timestamp": self.timestamp,
        }
        if self.provider_state is not None:
            result['providerState'] = deepcopy(self.provider_state)
        if self.continue_turn:
            result['continueTurn'] = True
        return result

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AssistantMessage":
        content = [block_from_dict(b) for b in (d.get("content") or []) if isinstance(b, dict)]
        kept: list[TextBlock | ThinkingBlock | ToolCallBlock] = [
            b for b in content if isinstance(b, (TextBlock, ThinkingBlock, ToolCallBlock))
        ]
        if len(kept) != len(content):
            raise ValueError("invalid assistant content")
        sr = str(d.get("stopReason") or "pending")
        if sr not in ("pending", "stop", "length", "toolUse", "error", "aborted"):
            sr = "stop"
        usage = d.get("usage")
        return cls(
            content=kept,
            stop_reason=sr,  # type: ignore[arg-type]
            usage=Usage.from_dict(usage) if isinstance(usage, dict) else None,
            timestamp=float(d.get("timestamp") or 0),
            provider_state=d.get('providerState'),
            continue_turn=d.get('continueTurn', False),
        )


@dataclass(frozen=True)
class ToolResultMessage:
    tool_call_id: str
    content: list[InputBlock] = field(default_factory=list)
    is_error: bool = False
    terminate: bool = False
    timestamp: float = 0.0
    role: str = "toolResult"

    def __post_init__(self):
        if any(not isinstance(b, InputBlock) for b in self.content):
            raise ValueError("invalid tool content")

    @property
    def text(self) -> str:
        return "".join(b.text for b in self.content if isinstance(b, TextBlock))

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": "toolResult",
            "toolCallId": self.tool_call_id,
            "content": [b.to_dict() for b in self.content],
            "isError": self.is_error,
            "terminate": self.terminate,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ToolResultMessage":
        content = [block_from_dict(b) for b in (d.get("content") or []) if isinstance(b, dict)]
        if any(not isinstance(b, InputBlock) for b in content):
            raise ValueError("invalid tool content")
        kept: list[InputBlock] = [
            b for b in content if isinstance(b, InputBlock)
        ]
        return cls(
            tool_call_id=str(d.get("toolCallId") or ""),
            content=kept,
            is_error=bool(d.get("isError")),
            terminate=bool(d.get("terminate")),
            timestamp=float(d.get("timestamp") or 0),
        )


@dataclass(frozen=True)
class CustomMessage:
    """Harness-internal message; converted to a user message at the LLM boundary."""

    kind: str
    text: str
    timestamp: float = 0.0
    role: str = "custom"

    def to_dict(self) -> dict[str, Any]:
        return {"role": "custom", "kind": self.kind, "text": self.text, "timestamp": self.timestamp}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CustomMessage":
        return cls(
            kind=str(d.get("kind") or "custom"),
            text=str(d.get("text") or ""),
            timestamp=float(d.get("timestamp") or 0),
        )


AgentMessage = UserMessage | AssistantMessage | ToolResultMessage | CustomMessage


def message_from_dict(d: dict[str, Any]) -> AgentMessage:
    role = str(d.get("role") or "")
    if role == "user":
        return UserMessage.from_dict(d)
    if role == "assistant":
        return AssistantMessage.from_dict(d)
    if role == "toolResult":
        return ToolResultMessage.from_dict(d)
    if role == "custom":
        return CustomMessage.from_dict(d)
    raise ValueError(f"unknown message role: {role!r}")


# ---------------------------------------------------------------------------
# Tool results / loop results
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AgentToolResult:
    content: list[InputBlock] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    terminate: bool = False
    is_error: bool = False

    def __post_init__(self):
        if any(not isinstance(b, InputBlock) for b in self.content):
            raise ValueError("invalid tool content")

    @classmethod
    def error(cls, message: str, *, terminate: bool = False) -> "AgentToolResult":
        return cls(content=[TextBlock(text=message)], details={}, terminate=terminate, is_error=True)


@dataclass(frozen=True)
class LoopDiagnostics:
    """Loop facts, independent of task quality and external accounting."""
    termination_reason: str
    provider_attempts: int
    provider_failures: int
    tool_requests: int
    tool_attempts: int
    tool_started: int
    tool_errors: int
    tool_denied: int
    tool_budget_skipped: int
    tool_output_skipped: int
    tool_limit_per_turn: int | None
    last_turn_tool_attempts: int
    turn_limit: int | None


@dataclass(frozen=True)
class AgentLoopResult:
    messages: list[AgentMessage]
    stop_reason: StopReason
    model: str = ""
    turn_count: int = 0
    tool_call_count: int = 0
    usage: Usage = field(default_factory=Usage)
    is_error: bool = False
    error_details: dict[str, Any] | None = None
    canonical_messages: list[AgentMessage] = field(default_factory=list)
    diagnostics: LoopDiagnostics | None = None


def encode_image_bytes(data: bytes, media_type: str) -> ImageBlock:
    return ImageBlock(data=base64.b64encode(data).decode("ascii"), media_type=media_type)


__all__ = [
    "TextBlock",
    "ThinkingBlock",
    "ToolCallBlock",
    "ImageBlock",
    "AudioBlock",
    "VideoBlock",
    "MediaBlock",
    "InputBlock",
    "ContentBlock",
    "block_from_dict",
    "StopReason",
    "Usage",
    "CUSTOM_KIND_COMPACTION",
    "CUSTOM_KIND_BRANCH",
    "UserMessage",
    "AssistantMessage",
    "ToolResultMessage",
    "CustomMessage",
    "AgentMessage",
    "message_from_dict",
    "AgentToolResult",
    "AgentLoopResult",
    "LoopDiagnostics",
    "encode_image_bytes",
]
