"""Semantic terminal colors and bounded visual primitives, without domain policy."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence
import math
import re
import os
from typing import Literal, TextIO

from .text import colors_enabled, pad_cells, truncate_cells, cell_width, safe_terminal_text

ColorDepth = Literal['none', 'ansi16', 'ansi256', 'truecolor']
RESET = '\x1b[0m'
SYNC_BEGIN = '\x1b[?2026h'
SYNC_END = '\x1b[?2026l'

# dark RGB, light RGB, dark/light palette index, basic foreground
_PALETTE = {
    'brand': ('d4974c', '9a5f1a', 179, 130, 33),
    'brand_alt': ('639cd9', '2b679e', 74, 25, 34),
    'muted': ('8b949e', '5f6b76', 245, 242, 2),
    'subtle': ('58626e', '8c96a0', 240, 246, 2),
    'success': ('6ec48e', '257a4a', 78, 29, 32),
    'warning': ('e0b060', 'a46a10', 179, 136, 33),
    'error': ('e07078', 'be3340', 167, 160, 31),
    'info': ('5fb8c4', '1d7685', 73, 30, 36),
    'surface_input': ('23272f', 'eeede8', 235, 255, 100),
    'surface_focus': ('2b3340', 'e3e8ef', 237, 254, 100),
    'surface_code': ('1d2229', 'f4f3ef', 234, 255, 100),
}


@dataclass(frozen=True)
class Theme:
    depth: ColorDepth = 'ansi16'
    light: bool = False

    def prefix(self, token: str = 'fg', *, bold: bool = False, italic: bool = False,
               dim: bool = False) -> str:
        if self.depth == 'none':
            return ''
        codes = [code for enabled, code in ((bold, '1'), (italic, '3'), (dim, '2')) if enabled]
        if token == 'fg':
            codes.append('39')
        else:
            dark, light, dark_index, light_index, basic = _PALETTE[token]
            background = token.startswith('surface_')
            channel = 48 if background else 38
            if self.depth == 'truecolor':
                rgb = light if self.light else dark
                codes.append(f'{channel};2;' + ';'.join(str(int(rgb[i:i + 2], 16)) for i in (0, 2, 4)))
            elif self.depth == 'ansi256':
                codes.append(f'{channel};5;{light_index if self.light else dark_index}')
            else:
                codes.append(str(47 if background and self.light else basic))
            if background:
                codes.append('39')
        return '\x1b[' + ';'.join(codes) + 'm'

    def paint(self, text: str, token: str = 'fg', *, bold: bool = False,
              italic: bool = False, dim: bool = False) -> str:
        prefix = self.prefix(token, bold=bold, italic=italic, dim=dim)
        return prefix + text + RESET if prefix and text else text

    def paint_rgb(self, text: str, dark: str, light: str, index: int | tuple[int, int], basic: int) -> str:
        if self.depth == 'none' or not text:
            return text
        rgb = light if self.light else dark
        if isinstance(index, tuple):
            index = index[1 if self.light else 0]
        code = ('38;2;' + ';'.join(str(int(rgb[i:i + 2], 16)) for i in (0, 2, 4))
                if self.depth == 'truecolor' else f'38;5;{index}' if self.depth == 'ansi256' else str(basic))
        return f'\x1b[{code}m{text}{RESET}'

    def bg_row(self, text: str, width: int, token: str = 'surface_focus') -> str:
        prefix = self.prefix(token)
        row = pad_cells(truncate_cells(text, width), width)
        return prefix + row.replace(RESET, RESET + prefix) + RESET if prefix else row

    def rule(self, width: int, title: str = '', tone: str = 'subtle') -> str:
        label = '── ' + title + ' ' if title else ''
        return self.paint(pad_cells(truncate_cells(label, width), width).replace(' ', '─')
                          if not title else truncate_cells(label + '─' * width, width, ellipsis=''), tone)

    def dot(self, tone: str = 'muted', *, filled: bool = True) -> str:
        return self.paint('●' if filled else '○', tone)

    def badge(self, text: str, tone: str = 'muted') -> str:
        return self.paint(safe_terminal_text(text), tone)

    def meter_bar(self, segments: Sequence[tuple[float, str]], *, width: int = 30) -> str:
        """Paint bounded cumulative proportions; plain output distinguishes segments."""
        width = max(0, width)
        used, total = 0, 0.0
        parts = []
        for index, (ratio, tone) in enumerate(segments):
            total = min(1.0, total + (max(0.0, ratio) if math.isfinite(ratio) else 0.0))
            end = min(width, int(total * width))
            glyph = '■' if self.depth != 'none' else ('#' if index == 0 else ':')
            parts.append(self.paint(glyph * (end - used), tone))
            used = end
        parts.append(self.paint(('□' if self.depth != 'none' else '·') * (width - used), 'subtle'))
        return ''.join(parts)

    def box_card(self, title: str, sections: Sequence[tuple[str, Sequence[str]]], *, width: int,
                 badge: str = '', footer: str = '') -> list[str]:
        """Wrap complete content inside a bounded card, or an open narrow layout."""
        width = max(1, min(width, 112))
        framed = width >= 54
        inner = width - 4 if framed else width
        def clean(value: str) -> str:
            return safe_terminal_text(value).replace('\n', ' ').replace('\t', ' ')
        def rule(label: str, *, first: bool = False, last: bool = False) -> str:
            left, right = ('╭', '╮') if first else ('╰', '╯') if last else ('├', '┤')
            text = truncate_cells('─ ' + clean(label) + ' ' if label else '', width - 2)
            if text:
                return (self.paint(left, 'subtle') + self.paint(text, 'brand' if first else 'brand_alt', bold=True)
                        + self.paint('─' * (width - 2 - cell_width(text)) + right, 'subtle'))
            return self.paint(left + '─' * (width - 2) + right, 'subtle')
        def body(value: str) -> list[str]:
            lines = _wrap_styled(value, inner)
            return [self.paint('│ ', 'subtle') + pad_cells(line, inner) + self.paint(' │', 'subtle')
                    if framed else line for line in lines]
        heading = clean(title) + (' · ' + clean(badge) if badge else '')
        lines = [rule(heading, first=True) if framed else self.paint(truncate_cells(heading, width), 'brand', bold=True)]
        for label, values in sections:
            if label:
                lines.extend([rule(label)] if framed else body(self.paint(clean(label), 'brand_alt', bold=True)))
            for value in values:
                lines.extend(body(value))
        if framed:
            # Footers wrap as content so long action hints remain accessible.
            if footer:
                lines.extend(body(self.paint(clean(footer), 'muted')))
            lines.append(rule('', last=True))
        elif footer:
            lines.extend(body(self.paint(clean(footer), 'muted')))
        return lines


def _wrap_styled(value: str, width: int) -> list[str]:
    """Wrap trusted styled content while keeping SGR codes out of cell counts."""
    lines, current, active, used = [], '', '', 0
    for token in re.findall(r'\x1b\[[0-9;:]*m|[^\x1b]', value):
        if token.startswith('\x1b'):
            current += token
            active = '' if token == RESET else active + token
            continue
        size = cell_width(token)
        if token == '\n' or used + size > width:
            lines.append(current + (RESET if active else ''))
            current, used = active, 0
            if token == '\n':
                continue
        current += token
        used += size
    lines.append(current + (RESET if active else ''))
    return lines


def detect_theme(stream: TextIO) -> Theme:
    light = os.environ.get('COLORFGBG', '').split(';')[-1] in {'7', '15'}
    if not colors_enabled(stream):
        return Theme('none', light)
    depth: ColorDepth = ('truecolor' if os.environ.get('COLORTERM', '').lower() in {'truecolor', '24bit'}
                        else 'ansi256' if '256color' in os.environ.get('TERM', '').lower() else 'ansi16')
    return Theme(depth, light)


def input_styles(stream: TextIO) -> tuple[str, str]:
    theme = detect_theme(stream)
    return theme.prefix('surface_input'), theme.prefix('brand', bold=True)


def progress_bar(ratio: float, width: int = 8) -> str:
    filled = min(width, max(0, int(ratio * width)))
    return '━' * filled + '─' * (width - filled)
