"""Validate bounded original audio and retain its exact container bytes."""
import base64
import hashlib
import io
import wave
from fruitfly_agent.core.data_model import AudioBlock, InlineMediaSource, ResourceMediaSource, MediaMetadata
from fruitfly_agent.core.data_model.media import MAX_MEDIA_BYTES
from .previews import _open_container


def original_audio(stream, size, mime, identity, capabilities, writer):
    if not capabilities.accepts(mime):
        return None
    limit = min(MAX_MEDIA_BYTES, capabilities.max_request_media_bytes or MAX_MEDIA_BYTES,
                capabilities.max_audio_bytes or MAX_MEDIA_BYTES)
    if size > limit:
        return None
    raw = stream.read(size+1)
    if len(raw) != size or (identity and "sha256:" + hashlib.sha256(raw).hexdigest() != identity):
        raise ValueError("audio resource changed")
    try:
        if mime == "audio/wav":
            with wave.open(io.BytesIO(raw), "rb") as source:
                n, rate, channels = source.getnframes(), source.getframerate(), source.getnchannels()
                if rate <= 0 or n <= 0 or len(source.readframes(n)) != n * channels * source.getsampwidth():
                    raise ValueError("invalid PCM recording")
                seconds = n / rate
        else:
            with _open_container(io.BytesIO(raw), "mp3") as container:
                track = next(iter(container.streams.audio), None)
                if not track or not container.duration:
                    raise ValueError("missing MP3 track or duration")
                seconds = container.duration / 1e6
                rate, channels = track.codec_context.sample_rate, track.codec_context.channels
                if next(container.decode(track), None) is None:
                    raise ValueError("no decodable samples")
    except (wave.Error, EOFError, OSError, ImportError):
        raise ValueError("unable to validate original audio") from None
    if capabilities.max_audio_seconds and seconds > capabilities.max_audio_seconds:
        return None
    metadata = MediaMetadata(size, seconds, sample_rate=rate, channels=channels)
    if not identity and writer:
        identity = writer(raw, mime, "tool:read")
    source_value = ResourceMediaSource(identity) if identity else InlineMediaSource(base64.b64encode(raw).decode())
    return AudioBlock(source=source_value, media_type=mime, metadata=metadata)
