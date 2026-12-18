"""Protocol-independent input limits and media values."""
import base64
from dataclasses import dataclass, field
import math
import re
from typing import Literal


def positive(value, *, seconds=False):
    if type(value) is int and value > 0:
        return
    if seconds and type(value) is float and math.isfinite(value) and value > 0:
        return
    raise ValueError("expected a positive finite media measurement")


def check_mime(value, modality):
    if not isinstance(value, str) or not re.fullmatch(modality + r"/[a-z0-9][a-z0-9.+_-]*", value):
        raise ValueError("invalid media MIME type")


@dataclass(frozen=True)
class InlineMediaSource:
    data: str = field(repr=False)
    kind: Literal["inline"] = "inline"

    def __post_init__(self):
        if (self.kind != "inline" or not isinstance(self.data, str) or not self.data
                or len(self.data) > 4 * ((32 * 1024**2 + 2) // 3)):
            raise ValueError("invalid inline media")
        try:
            raw = base64.b64decode(self.data, validate=True)
        except ValueError:
            raise ValueError("invalid media Base64") from None
        if len(raw) > 32 * 1024**2 or base64.b64encode(raw).decode() != self.data:
            raise ValueError("invalid inline media")

    @property
    def size_bytes(self):
        return len(self.data) // 4 * 3 - self.data[-2:].count("=")


@dataclass(frozen=True)
class ResourceMediaSource:
    resource_id: str
    kind: Literal["resource"] = "resource"

    def __post_init__(self):
        if (self.kind != "resource" or not isinstance(self.resource_id, str)
                or not re.fullmatch("sha256:[0-9a-f]{64}", self.resource_id)):
            raise ValueError("invalid media resource ID")


MediaSource = InlineMediaSource | ResourceMediaSource


@dataclass(frozen=True)
class MediaMetadata:
    size_bytes: int
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    sample_rate: int | None = None
    channels: int | None = None
    has_audio: bool | None = None

    def __post_init__(self):
        positive(self.size_bytes)
        for value in (self.width, self.height, self.sample_rate, self.channels):
            if value is not None:
                positive(value)
        if self.duration_seconds is not None:
            positive(self.duration_seconds, seconds=True)
        if self.has_audio is not None and type(self.has_audio) is not bool:
            raise ValueError("expected boolean has_audio")
        if self.has_audio is False and (self.sample_rate or self.channels):
            raise ValueError("silent media cannot have audio properties")


@dataclass(frozen=True)
class MediaCapabilities:
    input_modalities: frozenset[str] = frozenset({"text"})
    image_types: frozenset[str] = frozenset()
    audio_types: frozenset[str] = frozenset()
    video_types: frozenset[str] = frozenset()
    max_image_bytes: int | None = None
    max_audio_bytes: int | None = None
    max_video_bytes: int | None = None
    max_audio_seconds: float | None = None
    max_video_seconds: float | None = None
    max_request_media_bytes: int | None = None

    def __post_init__(self):
        for name, value in vars(self).items():
            if name.startswith("max_"):
                if value is not None:
                    positive(value, seconds=name.endswith("_seconds"))
                continue
            if not isinstance(value, (list, tuple, set, frozenset)) or not all(isinstance(v, str) for v in value):
                raise ValueError("invalid media capabilities")
            if len(value) != len(set(value)):
                raise ValueError("duplicate media capability")
            object.__setattr__(self, name, frozenset(value))
        if not {"text"} <= self.input_modalities <= {"text", "image", "audio", "video"}:
            raise ValueError("invalid input modalities")
        for kind in ("image", "audio", "video"):
            types = getattr(self, kind + "_types")
            if types and not self.supports(kind):
                raise ValueError("MIME types for disabled modality")
            for mime in types:
                check_mime(mime, kind)

    def supports(self, modality):
        return modality in self.input_modalities

    def accepts(self, mime):
        return mime in self.image_types or mime in self.audio_types or mime in self.video_types
