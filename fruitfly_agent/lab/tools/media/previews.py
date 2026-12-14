"""Optional decoders for explicitly selected, bounded observations."""
from contextlib import closing
import io
import math
import time
import wave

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


def _pages(stream, pages, vision):
    import pypdfium2 as pdf
    blocks = []
    with closing(pdf.PdfDocument(stream)) as doc:
        if max(pages) > len(doc):
            raise ValueError("page exceeds document length")
        for number in pages:
            with closing(doc[number - 1]) as page:
                blocks.append(TextBlock(text=f"Page {number} of {len(doc)}"))
                if vision:
                    width, height = page.get_size()
                    _pixels(width, height)
                    with closing(page.render(scale=min(2, 1280 / max(width, height)))) as bitmap:
                        blocks.append(_image(bitmap.to_pil()))
                else:
                    with closing(page.get_textpage()) as text:
                        length = text.count_chars()
                        body = text.get_text_range(0, min(4000, length)) if length else ""
                        blocks.append(TextBlock(text=(body or "[no extractable text]") +
                                                (" [truncated]" if length > 4000 else "")))
    return blocks


def _open_container(stream, demuxer):
    import av
    return av.open(stream, format=demuxer, options={"protocol_whitelist": "pipe",
                   "enable_drefs": "0", "use_absolute_path": "0"})


def _timed(stream, args, mime, frames, vision):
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
            if width * count > 32 * 1024**2:
                raise ValueError("choose a smaller PCM window")
            if len(audio.readframes(count)) != width * count:
                raise ValueError("incomplete audio window")
            return [TextBlock(text=f"PCM samples [{start}, {stop}), {rate} Hz, "
                             f"{audio.getnchannels()} channels. No listening or transcription.")]
    formats = {"video/mp4": "mov", "audio/mp4": "mov", "video/x-matroska": "matroska",
               "audio/flac": "flac", "application/ogg": "ogg", "audio/mpeg": "mp3", "image/gif": "gif"}
    if mime not in formats:
        raise ValueError("no interval decoder for this content")
    # A file object and a fixed demuxer prevent URL and playlist autodetection.
    with _open_container(stream, formats[mime]) as container:
        visual = next((s for s in container.streams.video
                       if not (s.disposition & s.disposition.attached_pic)), None)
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
        targets = sample_times(args, frames) if visual else []
        blocks = []
        samples = 0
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
                left = max(0, math.ceil((start - actual) * frame.sample_rate))
                right = min(frame.samples, math.ceil((end - actual) * frame.sample_rate))
                samples += max(0, right - left)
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
            return [TextBlock(text=f"{samples} decoded audio samples per channel. No listening or transcription.")]
        if not blocks:
            raise ValueError("no timestamped frames in interval")
        if targets:
            blocks.append(TextBlock(text=f"{len(targets)} requested samples unavailable"))
        blocks.append(TextBlock(text=f"Audio stream present: {bool(container.streams.audio)}. Audio not reviewed."
                                + ("" if vision else " Model has no image input.")))
        return blocks


def preview(stream, args, mime, frames, vision):
    try:
        if "region" in args:
            if not mime.startswith("image/") or not vision:
                raise ValueError("region requires an image and a vision-capable model")
            return _region(stream, args["region"])
        if "pages" in args:
            if mime != "application/pdf":
                raise ValueError("pages requires a PDF")
            return _pages(stream, args["pages"], vision)
        return _timed(stream, args, mime, frames, vision)
    except ImportError as exc:
        raise ValueError("preview decoder unavailable; install fruitfly-agent[media] or use view=metadata") from exc
    except (OSError, EOFError, wave.Error) as exc:
        raise ValueError("unable to decode this selection") from exc
