"""Pure Chat content encoding for verified in-memory inputs."""
from typing import Any
from fruitfly_agent.core.data_model import InputBlock, AudioBlock, VideoBlock, TextBlock


def encode_chat_part(block: InputBlock, data_url: bool) -> dict[str, Any]:
    if isinstance(block, TextBlock):
        return {'type': 'text', 'text': block.text}
    if not block.data:
        raise ValueError("unresolved media reference")
    if isinstance(block, VideoBlock):
        return {"type": "video_url", "video_url": {"url": f"data:{block.media_type};base64,{block.data}"}}
    if isinstance(block, AudioBlock):
        if not data_url and block.media_type not in ("audio/wav", "audio/mpeg"):
            raise ValueError("unsupported input_audio format")
        audio = ({'data': f'data:{block.media_type};base64,{block.data}'} if data_url
                 else {'data': block.data, 'format': 'wav' if block.media_type == 'audio/wav' else 'mp3'})
        return {'type': 'input_audio', 'input_audio': audio}
    return {'type': 'image_url', 'image_url': {'url': f'data:{block.media_type};base64,{block.data}'}}
