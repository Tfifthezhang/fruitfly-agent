"""Locally generated audio and changing video for offline tests."""
import io


def recording(video):
    import av
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="mp4" if video else "ipod") as output:
        audio = output.add_stream("aac", rate=16000)
        audio.codec_context.layout = "mono"
        if video:
            track = output.add_stream("mpeg4", rate=2)
            track.codec_context.width = track.codec_context.height = 32
            for value in (32, 200):
                picture = av.VideoFrame(32, 32, "yuv420p")
                for i, plane in enumerate(picture.planes):
                    plane.update(bytes([128 if i else value]) * plane.buffer_size)
                output.mux(track.encode(picture))
            output.mux(track.encode(None))
        frame = av.AudioFrame(format="s16", layout="mono", samples=16000)
        frame.sample_rate = 16000
        frame.planes[0].update((b"\x00\x30"*16 + b"\x00\xd0"*16)*500)
        output.mux(audio.encode(frame))
        output.mux(audio.encode(None))
    return buffer.getvalue()
