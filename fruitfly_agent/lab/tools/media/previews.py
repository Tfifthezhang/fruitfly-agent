"""Optional decoders for explicitly selected, bounded observations."""
import base64
import io
import math
import time
import wave

from fruitfly_agent.core.data_model import AudioBlock, MediaMetadata, InlineMediaSource
from fruitfly_agent.core.data_model.media import MAX_MEDIA_BYTES
from fruitfly_agent.core.data_model import TextBlock, encode_image_bytes


def sample_times(args, default_frames):
    start, end = args["start"], args["end"]
    span = end - start
    fps = args.get("fps")
    count = math.ceil(span * fps) if fps else default_frames
    return [start + (i / fps if fps else i * span / count) for i in range(count)
            if start + (i / fps if fps else i * span / count) < end]


def _pixels(width, height):
    if min(width, height) <= 0 or width * height > 40_000_000 or max(width, height) > 32768:
        raise ValueError("preview source dimensions exceed the supported bounds")


def _image(image):
    image.thumbnail((1280, 1280))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=88)
    return encode_image_bytes(buffer.getvalue(), "image/jpeg")


def _region(stream, region):
    from PIL import Image, ImageOps
    with Image.open(stream, formats=["PNG", "JPEG", "WEBP", "GIF"]) as source:
        _pixels(*source.size)
        oriented = ImageOps.exif_transpose(source)
        x, y, width, height = region
        if x + width > oriented.width or y + height > oriented.height:
            raise ValueError("region lies outside the oriented image")
        return [_image(oriented.crop((x, y, x + width, y + height)))]


def _open_container(stream, demuxer):
    import av
    return av.open(stream, format=demuxer, options={"protocol_whitelist": "pipe",
                   "enable_drefs": "0", "use_absolute_path": "0"})


def _clip(pcm, rate, channels, width):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setparams((channels, width, rate, 0, "NONE", ""))
        target.writeframes(pcm)
    raw = buffer.getvalue()
    return AudioBlock(source=InlineMediaSource(base64.b64encode(raw).decode("ascii")),
                      metadata=MediaMetadata(len(raw), len(pcm)/(rate*channels*width),
                                             sample_rate=rate, channels=channels))


def _timed(stream, args, mime, frames, vision, send_audio, *, soundtrack=False):
    if mime == "audio/wav":
        if "fps" in args:
            raise ValueError("fps requires visual frames")
        with wave.open(stream, "rb") as audio:
            rate = audio.getframerate()
            start = int(args["start"] * rate)
            stop = min(audio.getnframes(), int(args["end"] * rate))
            if stop <= start or not rate:
                raise ValueError("audio interval outside recording")
            audio.setpos(start)
            count = stop - start
            width = audio.getsampwidth() * audio.getnchannels()
            if width * count + 44 > MAX_MEDIA_BYTES:
                raise ValueError("choose a smaller PCM window")
            pcm = audio.readframes(count)
            if len(pcm) != width * count:
                raise ValueError("incomplete audio window")
            label = f"PCM samples [{start}, {stop}), {rate} Hz, {audio.getnchannels()} channels."
            if not send_audio:
                return [TextBlock(label + " No listening or transcription.")]
            return [TextBlock(label + f" Recording length {audio.getnframes() / rate:.3f} s."),
                    _clip(pcm, rate, audio.getnchannels(), audio.getsampwidth())]
    formats = {"video/mp4": "mov", "audio/mp4": "mov", "video/x-matroska": "matroska",
               "audio/flac": "flac", "application/ogg": "ogg", "audio/mpeg": "mp3", "image/gif": "gif"}
    if mime not in formats:
        raise ValueError("no interval decoder for this content")
    # A file object and a fixed demuxer prevent URL and playlist autodetection.
    with _open_container(stream, formats[mime]) as container:
        visual = next((s for s in container.streams.video
                       if not (s.disposition & s.disposition.attached_pic)), None)
        if soundtrack:
            visual = None
        track = visual or next(iter(container.streams.audio), None)
        if track is None:
            raise ValueError("no supported media stream")
        if visual is None and "fps" in args:
            raise ValueError("fps requires visual frames")
        # Container timestamps are in microseconds, frame.time is in seconds.
        origin = float(container.start_time or 0) / 1_000_000
        start, end = args["start"], args["end"]
        if start and mime != "image/gif":
            container.seek(int((start + origin) * 1_000_000))
        if visual:
            _pixels(track.codec_context.width, track.codec_context.height)
        if visual and getattr(container, "duration", None) and "fps" not in args:
            end = min(end, container.duration / 1e6)
            if end <= start:
                raise ValueError("video interval outside recording")
        targets = sample_times(dict(args, end=end), frames) if visual else []
        blocks = []
        samples = 0
        pcm = bytearray()
        if not visual and send_audio:
            import av
            # Keep the source rate so frame offsets remain sample-accurate.
            converter = av.AudioResampler(format="s16", layout="mono")
        deadline = time.monotonic() + 20
        for index, frame in enumerate(container.decode(track)):
            if index >= 5000 or time.monotonic() > deadline:
                raise ValueError("decoder budget exceeded; select a shorter window")
            if frame.time is None:
                continue
            actual = float(frame.time) - origin
            if actual >= end:
                break
            if not visual:
                rate = frame.sample_rate
                offset = round(actual * rate)
                left = max(0, math.ceil(start * rate) - offset)
                right = min(frame.samples, math.ceil(end * rate) - offset)
                if right <= left:
                    continue
                samples += right - left
                if send_audio:
                    if 2 * samples + 44 > MAX_MEDIA_BYTES or samples > rate * 60:
                        raise ValueError("choose a smaller PCM window")
                    converted, = converter.resample(frame)
                    if converted.samples != frame.samples:
                        raise ValueError("unexpected audio conversion length")
                    pcm.extend(memoryview(converted.planes[0])[left * 2:right * 2])
                continue
            if actual < start or actual < targets[0]:
                continue
            _pixels(frame.width, frame.height)
            covered = []
            while targets and targets[0] <= actual:
                covered.append(round(targets.pop(0), 6))
            blocks.append(TextBlock(text=f"Requested {covered} s, observed frame at {actual:.6f} s"))
            if vision:
                blocks.append(_image(frame.to_image()))
            if not targets:
                break
        if not visual:
            if not samples:
                raise ValueError("no decoded samples in interval")
            if not send_audio:
                return [TextBlock(text=f"{samples} decoded audio samples per channel. No listening or transcription.")]
            duration = (f" Container duration {container.duration / 1_000_000:.3f} s."
                        if container.duration is not None else "")
            return [TextBlock(f"Decoded {samples} samples at {rate} Hz, mono WAV." + duration),
                    _clip(pcm, rate, 1, 2)]
        if not blocks:
            raise ValueError("no timestamped frames in interval")
        if targets:
            blocks.append(TextBlock(text=f"{len(targets)} requested samples unavailable"))
        blocks.append(TextBlock("Frame preview only, intervening video was omitted." if vision
                                else "Visual content omitted, the model has no image input."))
        if not container.streams.audio:
            blocks.append(TextBlock("No audio track present."))
        elif not send_audio:
            blocks.append(TextBlock("Audio track omitted, no listening occurred."))
        return blocks


def preview(stream, args, mime, frames, vision, *, audio=False):
    try:
        if "region" in args:
            if not mime.startswith("image/") or not vision:
                raise ValueError("region requires an image and a vision-capable model")
            return _region(stream, args["region"])
        blocks = _timed(stream, args, mime, frames, vision, audio)
        if audio and mime.startswith("video/") and not any(isinstance(b, AudioBlock) for b in blocks):
            stream.seek(0)
            interval = {k: args[k] for k in ("start", "end")}
            try:
                blocks.extend(_timed(stream, interval, mime, frames, False, True, soundtrack=True))
            except (OSError, ValueError, EOFError):
                blocks.append(TextBlock("Soundtrack unavailable for this interval. No audio supplied."))
        return blocks
    except ImportError as exc:
        raise ValueError("preview decoder unavailable; install fruitfly-agent[media] or use view=metadata") from exc
    except (OSError, EOFError, wave.Error) as exc:
        raise ValueError("unable to decode this selection") from exc
