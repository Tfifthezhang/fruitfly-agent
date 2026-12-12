"""Generic option-menu input and rendering for terminal frontends."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import os
import select
import shutil
from typing import Any, Protocol, TextIO

from fruitfly_agent.interactive.terminal.io.controls import InputEnded, InputInterrupted
from fruitfly_agent.interactive.terminal.io.theme import Theme, detect_theme
from fruitfly_agent.interactive.terminal.io.input import LineEditor
from fruitfly_agent.interactive.terminal.io.screen import write_frame
from fruitfly_agent.interactive.terminal.io.text import (
    colors_enabled, is_tty, supports_ansi, safe_terminal_text, truncate_cells, cell_width, pad_cells,
)


class MenuAction(str, Enum):
    IGNORE = "ignore"
    UP = "up"
    DOWN = "down"
    ACTIVATE = "activate"
    TOGGLE = "toggle"
    PAGE_UP = "page_up"
    PAGE_DOWN = "page_down"
    SECTION_NEXT = "section_next"
    SECTION_PREVIOUS = "section_previous"
    BACK = "back"
    QUIT = "quit"


@dataclass(frozen=True)
class MenuEvent:
    action: MenuAction
    index: int | None = None


class MenuInput(Protocol):
    def read_event(self) -> MenuEvent: ...


@dataclass(frozen=True)
class MenuHelp:
    """Plain explanation supplied by a menu owner, independent of layout."""

    title: str
    text: str
    status: str = ''
    facts: tuple[tuple[str, str], ...] = ()
    note: str = ''


@dataclass(frozen=True)
class MenuRow:
    label: str
    detail: str = ""
    marker: str = ""
    depth: int = 0
    section: str = ""
    state: str = ""
    changed: bool = False
    references: tuple[tuple[str, str], ...] = ()
    help: MenuHelp | None = None
    value: str = ''


class RawTerminalMenuInput:
    """Read one POSIX terminal key while restoring terminal state every time."""

    def __init__(self, input_stream: TextIO) -> None:
        self.input = input_stream

    def read_event(self) -> MenuEvent:
        return self._read_event(None)

    def poll_event(self, timeout: float = .1) -> MenuEvent:
        """Bounded read using this same input owner while asynchronous work runs."""
        return self._read_event(timeout)

    def _read_event(self, timeout: float | None) -> MenuEvent:
        import termios
        import tty

        descriptor = self.input.fileno()
        previous = termios.tcgetattr(descriptor)
        blocking = os.get_blocking(descriptor)
        try:
            # Preserve keys queued between polls instead of flushing them.
            tty.setraw(descriptor, when=termios.TCSANOW)
            if timeout is not None:
                os.set_blocking(descriptor, False)
            if timeout is not None and not select.select([descriptor], [], [], timeout)[0]:
                return MenuEvent(MenuAction.IGNORE)
            try:
                first = os.read(descriptor, 1)
            except BlockingIOError:
                return MenuEvent(MenuAction.IGNORE)
            if not first or first == b"\x04":
                raise InputEnded
            if first == b"\x03":
                raise InputInterrupted
            sequence = first
            if first == b"\x1b":
                while len(sequence) < 8 and select.select(
                    [descriptor], [], [], 0.02
                )[0]:
                    try:
                        sequence += os.read(descriptor, 1)
                    except BlockingIOError:
                        break
            return self.decode(sequence)
        finally:
            try:
                os.set_blocking(descriptor, blocking)
            finally:
                termios.tcsetattr(descriptor, termios.TCSANOW if timeout is not None else termios.TCSADRAIN, previous)

    @staticmethod
    def decode(sequence: bytes) -> MenuEvent:
        if sequence in {b'n', b'N'}:
            return MenuEvent(MenuAction.SECTION_NEXT)
        if sequence in {b'p', b'P'}:
            return MenuEvent(MenuAction.SECTION_PREVIOUS)
        if sequence in {b"\x1b[A", b"k", b"K"}:
            return MenuEvent(MenuAction.UP)
        if sequence in {b"\x1b[B", b"j", b"J", b"\t"}:
            return MenuEvent(MenuAction.DOWN)
        if sequence in {b"\r", b"\n", b"\x1b[C"}:
            return MenuEvent(MenuAction.ACTIVATE)
        if sequence == b"\x1b[5~":
            return MenuEvent(MenuAction.PAGE_UP)
        if sequence == b"\x1b[6~":
            return MenuEvent(MenuAction.PAGE_DOWN)
        if sequence == b" ":
            return MenuEvent(MenuAction.TOGGLE)
        if sequence in {b"\x1b", b"\x1b[D", b"h", b"H"}:
            return MenuEvent(MenuAction.BACK)
        if sequence in {b"q", b"Q"}:
            return MenuEvent(MenuAction.QUIT)
        return MenuEvent(MenuAction.IGNORE)


class LineMenuInput:
    """Numbered fallback for redirected streams and non-ANSI terminals."""

    def __init__(self, line_editor: LineEditor) -> None:
        self.line_editor = line_editor

    def read_event(self) -> MenuEvent:
        value = self.line_editor.read_line()
        if value is None:
            raise InputEnded
        text = value.strip().casefold()
        if not text:
            return MenuEvent(MenuAction.ACTIVATE)
        if text.isdecimal():
            return MenuEvent(MenuAction.ACTIVATE, int(text) - 1)
        actions = {
            "up": MenuAction.UP,
            "k": MenuAction.UP,
            "down": MenuAction.DOWN,
            "j": MenuAction.DOWN,
            "space": MenuAction.TOGGLE,
            "pageup": MenuAction.PAGE_UP,
            "pagedown": MenuAction.PAGE_DOWN,
            "next": MenuAction.SECTION_NEXT,
            "previous": MenuAction.SECTION_PREVIOUS,
            "toggle": MenuAction.TOGGLE,
            "back": MenuAction.BACK,
            "b": MenuAction.BACK,
            "q": MenuAction.QUIT,
            "quit": MenuAction.QUIT,
            "/exit": MenuAction.QUIT,
        }
        return MenuEvent(actions.get(text, MenuAction.IGNORE))


class TerminalMenuRenderer:
    """Render generic rows; it has no knowledge of configuration semantics."""

    def __init__(self, output_stream: TextIO) -> None:
        self.output = output_stream
        self.ansi = supports_ansi(output_stream)
        self.color = colors_enabled(output_stream)
        self.numbered: bool | None = None
        self._rendered = False
        self._last_frame: dict[str, Any] = {}
        self.reference_page = 0
        self.detail_page = 0
        self.detail_pages = 1
        self._detail_focus: object = None

    def scroll_details(self, event: MenuEvent) -> bool:
        """Owners route detail paging through their existing input reader."""
        if event.action not in {MenuAction.PAGE_UP, MenuAction.PAGE_DOWN}:
            return False
        self.detail_page = min(self.detail_pages - 1, max(0,
            self.detail_page + (1 if event.action == MenuAction.PAGE_DOWN else -1)))
        return True

    def begin_input(self, prompt: str, *, selected: int | None = None) -> None:
        """Keep the current menu and focused field visible while borrowing its reader."""
        frame = self._last_frame or dict(title='Input', subtitle='', rows=(), selected=0)
        self.render(**{**frame, 'selected': frame['selected'] if selected is None else selected, 'notice': '', 'field': prompt,
            'instructions': 'Enter submit · Esc or /cancel keep current'})

    def render(
        self,
        *,
        title: str,
        subtitle: str,
        rows: tuple[MenuRow, ...],
        selected: int,
        notice: str = "",
        instructions: str = "↑↓ move · Enter select · Space toggle · Esc back · q quit",
        field: str = '',
        reference_page: int = 0,
        help_panel: bool = False,
        banner: tuple[str, ...] = (),
        breadcrumb: tuple[str, ...] = (),
        status_badge: str = '',
    ) -> None:
        if not field:
            self._last_frame = dict(title=title, subtitle=subtitle, rows=rows, selected=selected,
                notice=notice, instructions=instructions, reference_page=reference_page, help_panel=help_panel, banner=banner,
                breadcrumb=breadcrumb, status_badge=status_badge)
        try:
            size = os.get_terminal_size(self.output.fileno())
        except (AttributeError, OSError, ValueError):
            size = shutil.get_terminal_size(fallback=(80, 24))
        columns, height = max(8, size.columns), max(10, size.lines)
        selected = min(max(0, selected), len(rows) - 1) if rows else 0
        parts: list[str] = []
        write = parts.append
        numbered = not self.ansi if self.numbered is None else self.numbered
        if help_panel and self.ansi and not numbered:
            self._render_help_view(title=title, subtitle=subtitle, rows=rows, selected=selected,
                notice=notice, instructions=instructions, field=field, columns=columns,
                height=max(4, size.lines), breadcrumb=breadcrumb, status_badge=status_badge,
                theme=detect_theme(self.output))
            self._rendered = True
            return
        if self.ansi:
            write("\x1b[H")
        elif self._rendered:
            write("\n")
        self._rendered = True
        theme = detect_theme(self.output)
        def styled(value: str, style: str) -> str:
            return theme.paint(value, style, bold=style in {'fg', 'brand', 'brand_alt'})

        def plain(value: str) -> str:
            return safe_terminal_text(value).replace('\n', ' ').replace('\t', ' ')

        help_slots = (4 if height >= 18 else 3) if help_panel else 0
        compact = help_panel and self.ansi and height < 18
        field_lines = safe_terminal_text(field).splitlines()
        if self.ansi:
            field_limit = max(1, height - help_slots - 9) if help_panel else max(4, height // 2)
            field_lines = [truncate_cells(line, columns - 1) for line in field_lines[:field_limit]]

        subtitle_lines = [part for line in safe_terminal_text(subtitle).splitlines()
            for part in (_wrap_help(line, max(1, columns - 2)) or [''])]
        if self.ansi:
            subtitle_limit = (0 if height < 18 or field else 2) if help_panel else (1 if field else max(2, height - 12))
            subtitle_lines = subtitle_lines[:subtitle_limit]
        visible_banner = banner[:min(3, max(0, height - 18))] if self.ansi else banner
        for banner_line in visible_banner:
            write(truncate_cells(banner_line, columns - 1) + '\n')
        height -= len(visible_banner)
        heading = ' › '.join(breadcrumb) if breadcrumb else title
        if status_badge:
            heading += ' · ' + status_badge
        write(styled(truncate_cells(plain(heading), columns - 1) if self.ansi else plain(heading), 'brand') + ('\n' if compact else '\n\n'))
        if subtitle_lines:
            write(styled('\n'.join(subtitle_lines), 'muted') + '\n')
        if not compact:
            write('\n')
        start, end = 0, len(rows)
        self.reference_page = 0
        def reference_lines(row: MenuRow) -> list[str]:
            width = max(8, columns - 5 - 2 * row.depth)
            lines = [part for label, path in row.references
                    for part in _wrap_help(plain(label) + ': ' + plain(path), width)]
            limit = max(1, height - len(subtitle_lines) - len(field_lines) - bool(field) - 13 - help_slots)
            if self.ansi and not numbered and len(lines) > limit:
                pages = (len(lines) + limit - 1) // limit
                page = min(max(0, reference_page), pages - 1) if row is rows[selected] else 0
                if row is rows[selected]:
                    self.reference_page = page
                return lines[page * limit:(page + 1) * limit] + [f'Details {page + 1}/{pages} · PageUp/PageDown']
            return lines
        if self.ansi and not numbered and rows:
            # Titles are decorations on actionable rows, so they never consume
            # selection indices. Repeat the current section after scrolling.
            if help_panel:
                budget = max(2, height - (1 if compact else 3) - len(subtitle_lines) - help_slots
                    - (len(field_lines) + 1 if field_lines else 0) - (2 if notice else 0)
                    - (2 if compact else 4))
            else:
                budget = max(2, height - len(subtitle_lines) - len(field_lines) - bool(field) - 10)
            def cost(first: int, last: int) -> int:
                return sum(1 + bool(r.detail) + len(reference_lines(r)) + bool(r.section and
                    (i == first or r.section != rows[i - 1].section))
                    for i, r in enumerate(rows[first:last], first))
            selected = min(max(0, selected), len(rows) - 1)
            while start < selected and cost(start, selected + 1) > budget:
                start += 1
            end = selected + 1
            while end < len(rows) and cost(start, end + 1) <= budget:
                end += 1
            if start and not compact:
                write(styled('  ↑ More above\n', 'muted'))
        previous_section = ''
        for index in range(start, end):
            row = rows[index]
            if row.section and row.section != previous_section:
                write(styled('  ' + plain(row.section), 'brand_alt') + '\n')
            previous_section = row.section
            cursor = ('>' if numbered else '❯') if index == selected else ' '
            indent = '  ' * max(0, row.depth)
            number = f'{index + 1}. ' if numbered else ''
            marker = row.marker
            state = row.state or ('selected' if marker in {'✓', '[✓]', '●'} else '')
            label = plain(row.label)
            suffix = ' · Modified' if row.changed else ''
            prefix = f'{cursor} {number}{indent}'
            value = plain(row.value)
            if value:
                available = max(1, columns - cell_width(prefix + marker + suffix) - 4)
                if self.ansi:
                    value = truncate_cells(value, max(1, available // 2))
                    label = truncate_cells(label, max(1, available - cell_width(value) - 2))
                    label += ' ' * max(2, available - cell_width(label + value)) + value
                else:
                    label += '  ' + value
            if self.ansi:
                label = truncate_cells(label, max(1, columns - cell_width(prefix + marker + suffix) - 2))
            if self.color:
                fill = theme.prefix('surface_focus') if index == selected else ''
                focus = theme.prefix('brand' if index == selected else 'fg', bold=True)
                marker_style = 'success' if state in {'selected', 'enabled'} else 'warning' if state == 'unavailable' else 'subtle'
                marker_text = theme.paint(marker, marker_style) + fill + focus + ' ' if marker else ''
                if state == 'unavailable' and index != selected:
                    focus = theme.prefix('muted')
                line = f'{fill}{focus}{prefix}{marker_text}{label}'
                if suffix:
                    line += theme.prefix('warning') + suffix
                if index == selected:
                    line += ' ' * max(0, columns - 1 - cell_width(line))
                line += '\x1b[0m'
            else:
                line = prefix + (marker + ' ' if marker else '') + label + suffix
            write(line + '\n')
            if row.detail:
                detail = plain(row.detail)
                if self.ansi:
                    detail = truncate_cells(detail, max(1, columns - len(indent) - 5))
                write(styled('     ' + indent + detail, 'muted') + '\n')
            for reference in reference_lines(row):
                write(styled('     ' + indent + reference, 'muted') + '\n')
        if self.ansi and end < len(rows) and not compact:
            write(styled('  ↓ More below\n', 'muted'))
        if help_panel:
            explanation = rows[selected].help if rows else None
            # Reserve a stable footer even on Back or rows with no explanation.
            footer = [styled('─' * (columns - 1), 'muted')]
            footer.append(styled(truncate_cells(plain(explanation.title), columns - 1), 'fg') if explanation else '')
            detail = '\n'.join((explanation.status, explanation.text,
                *(f'{label}: {value}' for label, value in explanation.facts), explanation.note)) if explanation else ''
            body = _wrap_help(plain(detail), columns - 1) if explanation else []
            if self.ansi and not numbered:
                body = body[:help_slots - 2]
                if explanation and len(_wrap_help(plain(explanation.text), columns - 1)) > len(body):
                    body[-1] = truncate_cells(body[-1], columns - 3).rstrip('…') + ' …'
            footer.extend(styled(line, 'muted') for line in body)
            footer.extend([''] * max(0, help_slots - len(footer)))
            if self.ansi and not numbered:
                used = ''.join(parts).count('\n')
                tail = (2 if notice else 0) + (len(field_lines) + 1 if field_lines else 0) + 2
                write('\n' * max(0, height - help_slots - tail - used))
            write('\n'.join(footer) + '\n')
        if notice:
            error = notice.startswith(('Invalid', 'Cannot', 'Could not', 'Error', 'Experiment preview unavailable'))
            visible_notice = truncate_cells(plain(notice), columns - 1) if self.ansi else safe_terminal_text(notice)
            write('\n' + styled(visible_notice, 'error' if error else 'warning') + '\n')
        if field_lines:
            write('\n' + styled(field_lines[0], 'brand') + '\n')
            if len(field_lines) > 1:
                write('\n'.join(field_lines[1:]) + '\n')
        ending = '' if help_panel and self.ansi and not numbered else '\n'
        write('\n' + styled(truncate_cells(instructions, columns - 1) if self.ansi else instructions, 'muted') + ending)
        frame = ''.join(parts)
        if self.ansi:
            # Keep the last physical row free of a newline to avoid scrolling.
            frame = '\r\n'.join(line + '\x1b[K' for line in frame.rstrip('\n').split('\n')) + '\x1b[J'
        write_frame(self.output, frame)

    def _render_help_view(self, *, title: str, subtitle: str, rows: tuple[MenuRow, ...],
                          selected: int, notice: str, instructions: str, field: str,
                          columns: int, height: int, breadcrumb: tuple[str, ...],
                          status_badge: str, theme: Theme) -> None:
        width = min(columns - 1, 112)
        framed = width >= 54
        inner = width - 4 if framed else width
        split = columns >= 92 and height >= 18
        left_width = max(28, inner * 46 // 100) if split else inner
        right_width = inner - left_width - 3 if split else inner
        heading = ' › '.join(breadcrumb) if breadcrumb else title
        if status_badge:
            heading += ' · ' + status_badge
        def plain(text: str) -> str:
            return safe_terminal_text(text).replace('\t', ' ')
        def fit(text: str, size: int = inner) -> str:
            return truncate_cells(text, size)
        field_lines = [fit(plain(line)) for line in field.splitlines()][:max(1, min(4, height - 10))]
        tail = ([theme.paint(fit(plain(notice)), 'warning')] if notice else []) + field_lines
        body_height = max(1, height - 4 - len(tail))
        detail_height = body_height if split else min(5, max(2, body_height // 3))
        list_height = body_height if split else max(1, body_height - detail_height - 1)
        explanation = rows[selected].help if rows else None
        focus = (title, selected, explanation)
        if focus != self._detail_focus:
            self.detail_page = 0
            self._detail_focus = focus
        details = []
        if explanation:
            details.append(theme.paint(fit(plain(explanation.title), right_width), 'fg', bold=True))
            if explanation.status:
                details.extend(theme.paint(line, 'success' if explanation.status in {'Enabled', 'Ready'} else 'muted')
                    for line in _wrap_help(plain(explanation.status), right_width))
            for paragraph in explanation.text.splitlines():
                details.extend(theme.paint(line, 'muted') for line in _wrap_help(plain(paragraph), right_width) or [''])
            for label, value in explanation.facts:
                details.extend(_wrap_help(plain(label + ': ' + value), right_width))
            if explanation.note:
                details.extend(theme.paint(line, 'muted') for line in _wrap_help(plain(explanation.note), right_width))
        if rows:
            for label, value in rows[selected].references:
                details.extend(_wrap_help(plain(label + ': ' + value), right_width))
        page_size = max(1, detail_height - 1)
        self.detail_pages = max(1, (len(details) + page_size - 1) // page_size)
        self.detail_page = min(self.detail_page, self.detail_pages - 1)
        visible_details = details[self.detail_page * page_size:(self.detail_page + 1) * page_size]
        visible_details += [''] * (page_size - len(visible_details))
        visible_details.append(theme.paint(fit(f'Details {self.detail_page + 1}/{self.detail_pages} · PgUp/PgDn', right_width), 'muted')
                               if self.detail_pages > 1 else '')
        def row_lines(index: int, first: bool) -> list[str]:
            row = rows[index]
            result = []
            if row.section and (first or row.section != rows[index - 1].section):
                result.append(theme.paint(fit(plain(row.section), left_width), 'brand_alt', bold=True))
            prefix = ('❯ ' if index == selected else '  ') + '  ' * row.depth
            if row.marker:
                prefix += row.marker + ' '
            suffix = ' · Modified' if row.changed else ''
            label = plain(row.label)
            if row.value:
                value = fit(plain(row.value), max(1, left_width // 2))
                label = fit(label, max(1, left_width - cell_width(prefix + suffix + value) - 2))
                label = pad_cells(label, max(1, left_width - cell_width(prefix + suffix + value) - 1)) + ' ' + value
            line = fit(prefix + label + suffix, left_width)
            if row.marker:
                state = row.state or ('selected' if row.marker in {'✓', '[✓]', '●'} else '')
                tone = 'success' if state in {'selected', 'enabled'} else 'warning' if state == 'unavailable' else 'subtle'
                marker = theme.paint(row.marker, tone)
                if index == selected:
                    marker += theme.prefix('brand', bold=True)
                line = line.replace(row.marker, marker, 1)
            result.append(theme.bg_row(theme.paint(line, 'brand', bold=True), left_width)
                if index == selected else line)
            if row.detail:
                result.append(theme.paint(fit('    ' + plain(row.detail), left_width), 'muted'))
            return result
        start = selected
        # Keep focus visible, then fill available space above and below it.
        indicators = list_height >= 4
        budget = max(1, list_height - (2 if indicators else 0))
        while start > 0 and sum(len(row_lines(i, i == start - 1)) for i in range(start - 1, selected + 1)) <= budget:
            start -= 1
        left: list[str] = []
        end = start
        while end < len(rows):
            addition = row_lines(end, end == start)
            if len(left) + len(addition) > budget and end > selected:
                break
            left.extend(addition)
            end += 1
        if indicators:
            left = ([theme.paint('↑ More above', 'muted')] if start else ['']) + left
            left.append(theme.paint('↓ More below', 'muted') if end < len(rows) else '')
        elif len(left) > list_height:
            left = left[-list_height:]
        left = left[:list_height] + [''] * max(0, list_height - len(left))
        content = [pad_cells(left[i], left_width) + theme.paint(' │ ', 'subtle') + visible_details[i]
                   for i in range(body_height)] if split else [*left, theme.paint('─' * inner, 'subtle'), *visible_details]
        content = content[:body_height]
        content += [''] * max(0, body_height - len(content))
        subtitle_line = theme.paint(fit(plain(subtitle).replace('\n', ' · ')), 'muted')
        # Headers and footers are part of one bounded frame, including short screens.
        content = [subtitle_line, *content, *tail, theme.paint(fit(instructions), 'muted')]
        lines = theme.box_card(heading, (('', content),), width=width) if framed else [
            theme.paint(fit(plain(heading)), 'brand', bold=True), *content]
        lines = lines[:height]
        frame = '\x1b[H' + '\r\n'.join(line + '\x1b[K' for line in lines) + '\x1b[J'
        write_frame(self.output, frame)


def _wrap_help(text: str, width: int) -> list[str]:
    """Wrap words and long tokens using terminal cells rather than code points."""
    lines: list[str] = []
    line = ''
    for word in text.split():
        candidate = line + (' ' if line else '') + word
        if cell_width(candidate) <= width:
            line = candidate
            continue
        if line:
            lines.append(line)
        line = ''
        for char in word:
            if line and cell_width(line + char) > width:
                lines.append(line)
                line = ''
            line += char
    if line:
        lines.append(line)
    return lines


def create_menu_input(
    input_stream: TextIO,
    output_stream: TextIO,
    line_editor: LineEditor,
) -> MenuInput:
    """Use immediate keys on a real ANSI TTY and numbered input elsewhere."""

    if (
        is_tty(input_stream)
        and is_tty(output_stream)
        and supports_ansi(output_stream)
        and os.name == "posix"
    ):
        return RawTerminalMenuInput(input_stream)
    return LineMenuInput(line_editor)


__all__ = [
    "navigate_menu",
    "LineMenuInput",
    "MenuAction",
    "MenuEvent",
    "MenuInput",
    "MenuRow",
    "MenuHelp",
    "RawTerminalMenuInput",
    "TerminalMenuRenderer",
    "create_menu_input",
]


def navigate_menu(event: MenuEvent, selected: int, size: int) -> tuple[int, bool]:
    if event.index is not None:
        return (event.index, False) if 0 <= event.index < size else (selected, True)
    if event.action == MenuAction.UP:
        return (selected - 1) % size, True
    if event.action == MenuAction.DOWN:
        return (selected + 1) % size, True
    return selected, False

