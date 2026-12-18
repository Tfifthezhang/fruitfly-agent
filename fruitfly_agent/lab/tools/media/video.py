"""Bounded MP4 interval encoding with timestamped pictures and audio."""
from fractions import Fraction
import io
import math
import time

from fruitfly_agent.core.data_model.media import MAX_MEDIA_BYTES
from .previews import _open_container, _pixels


class _Output(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_MEDIA_BYTES:
            raise ValueError("video exceeds output limit, choose a shorter interval")
        return super().write(data)


def clip_mp4(stream, mime, start, end):
    """Decode only the selected interval. Keep each stream on the source clock."""
    import av
    demuxer = "matroska" if mime == "video/x-matroska" else "mov"
    output = _Output()
    deadline = time.monotonic() + 20
    with _open_container(stream, demuxer) as source:
        visual = next((v for v in source.streams.video if not v.disposition & v.disposition.attached_pic), None)
        if not visual:
            raise ValueError("video stream required")
        sound = next(iter(source.streams.audio), None)
        width, height = visual.codec_context.width, visual.codec_context.height
        _pixels(width, height)
        origin = (source.start_time or 0) / 1e6
        duration = source.duration / 1e6 if source.duration else None
        if duration:
            end = min(end, duration)
        if not start < end <= start + 60:
            raise ValueError("choose a valid video interval up to 60 seconds")
        if start:
            source.seek(int((start + origin) * 1e6))
        with av.open(output, "w", format="mp4") as target:
            pictures = target.add_stream("mpeg4", rate=visual.average_rate or 30)
            codec = pictures.codec_context
            codec.width, codec.height = width, height
            codec.time_base = Fraction(1, 30000)
            streams = [visual]
            if sound:
                streams.append(sound)
                rate = sound.codec_context.sample_rate
                if not 8000 <= rate <= 96000:
                    raise ValueError("unsupported soundtrack sample rate")
                audio = target.add_stream("aac", rate=rate)
                audio.codec_context.layout = "mono"
                converter = av.AudioResampler(format="s16", layout="mono", rate=rate)
            frames = samples = 0
            done = set()
            for index, frame in enumerate(source.decode(*streams)):
                if index >= 5000 or time.monotonic() > deadline:
                    raise ValueError("decoder budget exceeded, choose a shorter interval")
                if frame.time is None:
                    raise ValueError("missing stream timestamp")
                t = float(frame.time) - origin
                if t >= end:
                    done.add(type(frame))
                    if len(done) == len(streams):
                        break
                    continue
                if isinstance(frame, av.VideoFrame):
                    if t < start:
                        continue
                    _pixels(frame.width, frame.height)
                    picture = frame.reformat(width=width, height=height, format="yuv420p")
                    picture.time_base = codec.time_base
                    picture.pts = round((t-start) * 30000)
                    target.mux(pictures.encode(picture))
                    frames += 1
                elif sound:
                    offset = round(t * rate)
                    left = max(0, math.ceil(start * rate) - offset)
                    right = min(frame.samples, math.ceil(end * rate) - offset)
                    if left >= right:
                        continue
                    converted, = converter.resample(frame)
                    pcm = av.AudioFrame(format="s16", layout="mono", samples=right-left)
                    pcm.planes[0].update(bytes(converted.planes[0])[2*left:2*right])
                    pcm.sample_rate = rate
                    pcm.time_base = Fraction(1, rate)
                    pcm.pts = offset + left - math.ceil(start * rate)
                    target.mux(audio.encode(pcm))
                    samples += right-left
            if not frames or (sound and not samples):
                raise ValueError("missing video frames or soundtrack in selected interval")
            target.mux(pictures.encode(None))
            if sound:
                target.mux(audio.encode(None))
    return output.getvalue(), duration, end
