"""Terminal session picker over renderer-neutral resume candidates."""

from __future__ import annotations

from datetime import datetime
import sys
import time
import select
from typing import TextIO

from fruitfly_agent.interactive.contracts.models import ResumableSession
from fruitfly_agent.interactive.terminal.io.input import LineEditor, create_line_editor
from fruitfly_agent.interactive.terminal.io.menu import (
    MenuAction,
    MenuInput,
    MenuRow,
    TerminalMenuRenderer,
    create_menu_input,
)


class TerminalResumeFrontend:
    """Choose saved history and show unavailable files without reading storage directly."""

    def __init__(
        self,
        sessions: tuple[ResumableSession, ...],
        *,
        input_stream: TextIO | None = None,
        output_stream: TextIO | None = None,
        line_editor: LineEditor | None = None,
        menu_input: MenuInput | None = None,
    ) -> None:
        self.sessions = sessions
        self.input = input_stream or sys.stdin
        self.output = output_stream or sys.stdout
        self.line_editor = line_editor or create_line_editor(self.input, self.output)
        self.menu_input = menu_input or create_menu_input(
            self.input,
            self.output,
            self.line_editor,
        )
        self.renderer = TerminalMenuRenderer(self.output)

    def run(self, *, updates=None) -> ResumableSession | None:
        selected = 0
        notice = ""
        loading = updates is not None
        rendered = None
        while True:
            selected_path = self.sessions[selected].path if selected < len(self.sessions) else None
            if updates is not None:
                sessions, loading, error = updates()
                if error:
                    raise RuntimeError(error)
                if sessions is not None:
                    self.sessions = sessions
                    if selected_path:
                        selected = next((i for i, item in enumerate(sessions) if item.path == selected_path), 0)
            rows = tuple(self._row(item) for item in self.sessions) + (
                MenuRow('Back', 'Keep using the current session'),)
            selected = min(selected, len(rows) - 1)
            state = (rows, selected, notice, loading)
            if state != rendered:
                self.renderer.render(
                    title="FruitFlyAgent · resume",
                    subtitle=(
                        "Continue saved history using the selected current configuration."
                    ),
                    rows=rows,
                    selected=selected,
                    notice=notice or ('Loading saved sessions…' if loading else ''),
                    instructions=(
                        "↑↓ move · Enter resume · Esc back · q close menu"
                        if self.renderer.ansi
                        else (
                            "Enter an option number; blank selects highlighted; "
                            "q closes the menu"
                        )
                    ),
                )
                rendered = state
            poll = getattr(self.menu_input, 'poll_event', None)
            if loading and poll is None:
                try:
                    ready = select.select([self.input], [], [], .05)[0]
                except (OSError, ValueError, TypeError):
                    time.sleep(.05)
                    continue
                if not ready:
                    continue
                event = self.menu_input.read_event()
            else:
                event = poll(.1) if loading else self.menu_input.read_event()
            if event.index is not None and 0 <= event.index < len(rows):
                selected = event.index
            elif event.action == MenuAction.UP:
                selected = (selected - 1) % len(rows)
                continue
            elif event.action == MenuAction.DOWN:
                selected = (selected + 1) % len(rows)
                continue
            if event.action in {MenuAction.BACK, MenuAction.QUIT}:
                return None
            if event.action != MenuAction.ACTIVATE:
                continue
            if selected == len(self.sessions):
                return None
            if not self.sessions[selected].available:
                notice = self.sessions[selected].reason
                continue
            return self.sessions[selected]

    @staticmethod
    def _row(session: ResumableSession) -> MenuRow:
        timestamp = datetime.fromtimestamp(session.modified_at).astimezone()
        label = (
            f"{timestamp:%Y-%m-%d %H:%M:%S} · "
            f"{session.message_count} messages"
        )
        if session.title:
            label = session.title
        detail = f"{timestamp:%Y-%m-%d %H:%M:%S} · {session.model} · {session.user_turns} user turns · {session.message_count} messages · Available"
        if not session.title:
            detail += ' · ' + session.path
        if not session.available:
            detail = f"Unavailable: {session.reason} · {session.path}"
        age = max(0, time.time() - session.modified_at)
        relative = (f'{int(age // 60)}m ago' if age < 3600 else f'{int(age // 3600)}h ago' if age < 86400
                    else f'{int(age // 86400)}d ago' if age < 604800 else f'{timestamp:%Y-%m-%d}')
        return MenuRow(label, detail, value=relative, state='' if session.available else 'unavailable')


__all__ = ["TerminalResumeFrontend"]
