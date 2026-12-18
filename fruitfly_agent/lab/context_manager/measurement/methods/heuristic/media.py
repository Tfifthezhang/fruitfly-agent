"""Conservative occupancy of projected media without reading any artifact."""
import math
from fruitfly_agent.core.data_model import VideoBlock


AUDIO_CLIP_TOKENS = 1800  # Fixed heuristic for a clip of at most 60 seconds.
IMAGE_TOKENS = 1200  # Fixed estimate; actual image token usage is model-specific.


def timed_tokens(block):
    if block.metadata is None:
        return AUDIO_CLIP_TOKENS
    duration = block.metadata.duration_seconds
    if duration is None:
        raise ValueError("unknown media duration, select a bounded interval")
    seconds = math.ceil(duration)
    if isinstance(block, VideoBlock):
        return seconds * (IMAGE_TOKENS + (30 if block.metadata.has_audio is not False else 0))
    return seconds * 30
