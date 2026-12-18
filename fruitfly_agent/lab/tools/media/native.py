"""Inspect bounded ISO media through fixed demuxers before retaining original bytes."""
import base64
import hashlib
import io

from fruitfly_agent.core.data_model import (
    AudioBlock, VideoBlock, MediaMetadata, InlineMediaSource, ResourceMediaSource,
)
from fruitfly_agent.core.data_model.media import MAX_MEDIA_BYTES
from .previews import _open_container, _pixels


def original_mp4(stream, size, identity, capabilities, writer):
    if size > min(MAX_MEDIA_BYTES, capabilities.max_request_media_bytes or MAX_MEDIA_BYTES):
        raise ValueError("media exceeds request bound, select an interval")
    raw = stream.read(size + 1)
    if len(raw) != size or (identity and "sha256:" + hashlib.sha256(raw).hexdigest() != identity):
        raise ValueError("media size or digest changed")
    try:
        with _open_container(io.BytesIO(raw), "mov") as container:
            video = next((s for s in container.streams.video if not s.disposition & s.disposition.attached_pic), None)
            audio = next(iter(container.streams.audio), None)
            if not video and not audio:
                raise ValueError("no usable media stream")
            kind = "video" if video else "audio"
            mime = kind + "/mp4"
            if not capabilities.accepts(mime):
                return None
            limit = getattr(capabilities, f"max_{kind}_bytes")
            seconds = getattr(capabilities, f"max_{kind}_seconds")
            duration = container.duration / 1e6 if container.duration else None
            if not duration:
                raise ValueError("unknown duration, select a bounded interval")
            if (limit and size > limit) or (seconds and (not duration or duration > seconds)):
                raise ValueError("media exceeds model limit, select an interval")
            if video:
                _pixels(video.codec_context.width, video.codec_context.height)
            metadata = MediaMetadata(size, duration,
                video.codec_context.width if video else None,
                video.codec_context.height if video else None,
                audio.codec_context.sample_rate if audio else None,
                audio.codec_context.channels if audio else None,
                bool(audio) if video else None)
    except ImportError:
        raise ValueError("MP4 inspection requires the media extra") from None
    except OSError:
        raise ValueError("invalid MP4 container") from None
    if not identity and writer:
        identity = writer(raw, mime, "tool:read")
    source = ResourceMediaSource(identity) if identity else InlineMediaSource(base64.b64encode(raw).decode())
    return (VideoBlock if video else AudioBlock)(source=source, media_type=mime, metadata=metadata)


def attachment(stream, size, capabilities):
    """Snapshot local attachment content before queueing or granting a resource."""
    from fruitfly_agent.core.data_model import encode_image_bytes
    from fruitfly_agent.core.data_model.media import MAX_IMAGE_BYTES, image_type, validate_image
    from .detection import detect
    from .previews import preview

    prefix = stream.read(4096)
    stream.seek(0)
    if image_type(prefix):
        raw = stream.read(MAX_IMAGE_BYTES + 1)
        return encode_image_bytes(raw, validate_image(raw))
    if not 0 < size <= MAX_MEDIA_BYTES:
        raise ValueError("attachment exceeds the bounded input size")
    mime = detect(prefix)
    if mime in ("audio/wav", "audio/mpeg"):
        from .audio import original_audio
        block = original_audio(stream, size, mime, None, capabilities, None)
        if block:
            return block
        stream.seek(0)
    if mime in ("audio/mp4", "video/mp4"):
        block = original_mp4(stream, size, None, capabilities, None)
        if block:
            return block
        stream.seek(0)
    if (mime.startswith("audio/") or mime == "application/ogg") and capabilities.accepts("audio/wav"):
        import wave
        if mime == "audio/wav":
            raw = stream.read(size + 1)
        else:
            with _open_container(io.BytesIO(stream.read(size + 1)), {"audio/mp4": "mov", "audio/mpeg": "mp3",
                    "audio/flac": "flac", "application/ogg": "ogg"}[mime]) as container:
                if not container.duration or container.duration > 60_000_000 or container.streams.video:
                    raise ValueError("use read with a bounded audio interval")
            stream.seek(0)
            clip = preview(stream, {"start": 0, "end": 60}, mime, 1, False, audio=True)[-1]
            raw = base64.b64decode(clip.data, validate=True)
        with wave.open(io.BytesIO(raw), "rb") as source:
            n = source.getnframes()
            rate = source.getframerate()
            channels = source.getnchannels()
            if not 0 < n <= rate * 60 or len(source.readframes(n)) != n * channels * source.getsampwidth():
                raise ValueError("use read with a bounded audio interval")
        return AudioBlock(source=InlineMediaSource(base64.b64encode(raw).decode()), media_type="audio/wav",
                          metadata=MediaMetadata(len(raw), n/rate, sample_rate=rate, channels=channels))
    raise ValueError("unsupported attachment format or active model input modality")
