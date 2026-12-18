"""Estimate text and images for the shared request meter.

The CJK heuristic counts a CJK character as one token and other characters
as quarter tokens. Round each text estimate up to a whole token.
"""

from __future__ import annotations

import json
from .media import IMAGE_TOKENS, timed_tokens
import math
import re
from typing import Callable

from fruitfly_agent.core.data_model.messages import AudioBlock, VideoBlock
from fruitfly_agent.core.data_model import (
    AgentMessage,
    AssistantMessage,
    CustomMessage,
    ImageBlock,
    TextBlock,
    ThinkingBlock,
    ToolCallBlock,
    ToolResultMessage,
    UserMessage,
)

_CJK_RANGES = (
    (0x4E00, 0x9FFF),  # CJK Unified
    (0x3400, 0x4DBF),  # Extension A
    (0x3000, 0x303F),  # CJK punctuation
    (0xFF00, 0xFFEF),  # fullwidth forms
    (0x3040, 0x30FF),  # kana
    (0xAC00, 0xD7AF),  # hangul
)


_CJK = re.compile('[' + ''.join(chr(lo) + '-' + chr(hi) for lo, hi in _CJK_RANGES) + ']+')


def count_cjk_chars(text: str) -> int:
    if text.isascii():
        return 0
    return sum(match.end() - match.start() for match in _CJK.finditer(text))


def text_units(text: str) -> int:
    """Unrounded quarter tokens for additive prompt sizing."""
    return len(text) + 3 * count_cjk_chars(text)


def estimate_tokens(text: str) -> int:
    """chars/4 heuristic with CJK chars counting as one token each."""
    return (text_units(text) + 3) // 4


def estimate_tokens_chars_div_4(text: str) -> int:
    """Original language-agnostic chars/4 heuristic."""

    return math.ceil(len(text) / 4)


TOKEN_ESTIMATORS = (
    "heuristic_cjk",
    "chars_div_4",
)


def resolve_token_estimator(name: str) -> Callable[[str], int]:
    """Resolve a serializable estimator ID without arbitrary imports."""

    if name == "heuristic_cjk":
        return estimate_tokens
    if name == "chars_div_4":
        return estimate_tokens_chars_div_4
    available = ", ".join(TOKEN_ESTIMATORS)
    raise ValueError(f"unknown token estimator {name!r}; available: {available}")


def estimate_message_tokens(
    message: AgentMessage,
    estimate_text: Callable[[str], int] = estimate_tokens,
) -> int:
    if isinstance(message, UserMessage):
        if isinstance(message.content, str):
            return estimate_text(message.content)
        total = 0
        for block in message.content:
            if isinstance(block, TextBlock):
                total += estimate_text(block.text)
            elif isinstance(block, (AudioBlock, VideoBlock)):
                total += timed_tokens(block)
            elif isinstance(block, ImageBlock):
                total += IMAGE_TOKENS
        return total
    if isinstance(message, AssistantMessage):
        total = 0
        for part in message.content:
            if isinstance(part, TextBlock):
                total += estimate_text(part.text)
            elif isinstance(part, ThinkingBlock):
                total += estimate_text(part.thinking)
            elif isinstance(part, ToolCallBlock):
                total += estimate_text(part.name + json.dumps(part.input, ensure_ascii=False))
            elif isinstance(part, ImageBlock):
                total += IMAGE_TOKENS
        return total
    if isinstance(message, ToolResultMessage):
        return sum(estimate_text(b.text) if isinstance(b, TextBlock) else IMAGE_TOKENS
                   if isinstance(b, ImageBlock) else timed_tokens(b) for b in message.content)
    if isinstance(message, CustomMessage):
        return estimate_text(message.text)
    return 0


__all__ = [
    "estimate_tokens",
    "estimate_tokens_chars_div_4",
    "estimate_message_tokens",
    "resolve_token_estimator",
    "TOKEN_ESTIMATORS",
    "count_cjk_chars",
    "IMAGE_TOKENS",
]
