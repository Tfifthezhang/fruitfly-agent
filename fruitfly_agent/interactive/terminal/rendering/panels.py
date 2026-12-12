"""Render read-only command panels without knowing the originating command."""
from __future__ import annotations

from fruitfly_agent.interactive.contracts.commands import CommandPanel, CommandResult
from fruitfly_agent.interactive.terminal.io.text import (
    cell_width, pad_cells, safe_terminal_text, truncate_cells,
)
from fruitfly_agent.interactive.terminal.io.theme import Theme


def _plain(text: str) -> str:
    return " ".join(safe_terminal_text(text).split())


def _wrap(text: str, width: int) -> list[str]:
    remaining = _plain(text)
    lines = []
    while cell_width(remaining) > width:
        prefix = truncate_cells(remaining, width, ellipsis="")
        boundary = prefix.rfind(" ")
        if boundary > 0:
            prefix = prefix[:boundary]
        lines.append(prefix)
        remaining = remaining[len(prefix):].lstrip()
    return [*lines, remaining]


def render_command_panel(panel: CommandPanel, *, columns: int = 80, color: bool = False, theme: Theme | None = None,
                         framed: bool = True) -> str:
    """Keep all row text, wrapping into stacked rows on narrow terminals."""
    width = max(4, columns - 1)
    theme = theme if color and theme is not None else Theme('ansi16' if color else 'none')
    if framed and width >= 54:
        width = min(width, 108)
        sections = []
        if panel.meter is not None:
            sections.append(('', _meter_lines(panel, theme, width - 4)))
        for section in panel.sections:
            label_width = min(24, max((cell_width(_plain(label)) for label, _ in section.rows), default=0))
            values = []
            for label, value in section.rows:
                label, value = _plain(label), _plain(value)
                if cell_width(label) > label_width:
                    values.extend(_wrap(label, width - 4))
                    values.extend('  ' + line for line in _wrap(value, width - 6))
                    continue
                parts = _wrap(value, width - label_width - 6)
                values.append(theme.paint(pad_cells(label, label_width), 'muted') + '  ' + parts[0])
                values.extend(' ' * (label_width + 2) + line for line in parts[1:])
            sections.append((section.title, values))
        return '\n'.join(theme.box_card(panel.title, sections, width=width, footer=panel.footer)) + '\n'
    title = truncate_cells(_plain(panel.title), width)
    lines = [theme.paint(title, 'brand', bold=True), ""]
    if panel.meter is not None:
        lines.extend(_meter_lines(panel, theme, width))
    for section in panel.sections:
        heading = truncate_cells(" " + _plain(section.title) + " ", width)
        lines.append(theme.rule(width, heading.strip(), 'brand_alt') if color else heading.strip())
        label_width = min(24, max((cell_width(_plain(label)) for label, _ in section.rows), default=0))
        for label, value in section.rows:
            label, value = _plain(label), _plain(value)
            if width < 52 or cell_width(label) > label_width:
                lines.extend("  " + line for line in _wrap(label, width - 2))
                indent = min(4, width - 2)
                lines.extend(" " * indent + line for line in _wrap(value, width - indent))
            else:
                continuation = " " * (label_width + 4)
                wrapped = _wrap(value, width - label_width - 4)
                lines.append("  " + pad_cells(label, label_width) + "  " + wrapped[0])
                lines.extend(continuation + line for line in wrapped[1:])
        lines.append("")
    if panel.footer:
        for line in _wrap(panel.footer, width):
            lines.append(theme.paint(line, 'muted'))
    return "\n".join(lines) + "\n"


def _meter_lines(panel: CommandPanel, theme: Theme, width: int) -> list[str]:
    meter = panel.meter
    if meter is None:
        return []
    if meter.value is None or not meter.capacity or meter.capacity <= 0:
        return _wrap('unknown · no matching request measurement or configured capacity', width)
    ratio = meter.value / meter.capacity
    reserve = max(0, meter.reserve) if meter.reserve is not None else None
    input_capacity = meter.capacity - reserve if reserve is not None else meter.capacity
    pressure = meter.value / input_capacity if input_capacity > 0 else 1.0
    tone = 'error' if pressure >= .9 else 'warning' if pressure >= .7 else 'brand'
    segments = [(ratio, tone)]
    if reserve is not None:
        segments.append((reserve / meter.capacity, 'muted'))
    bar = theme.meter_bar(segments, width=min(30, width))
    return [bar, *_wrap(('~' if meter.estimated else '') + f'{ratio:.1%} input / window · '
            + ('# input · : output reserve · · available' if theme.depth == 'none'
               else '■ input + output reserve · □ available'), width)]


def panel_result(panel: CommandPanel) -> CommandResult:
    """Supply the same sections to structured and plain command consumers."""
    return CommandResult(text=render_command_panel(panel, framed=False), panel=panel)
