"""Startup choices and cancellable waiting, without runtime construction."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
import signal
import sys
import time
from typing import TextIO

from fruitfly_agent.interactive.contracts.startup import StartupAction, StartupSnapshot
from fruitfly_agent.interactive.terminal.rendering.welcome import render_mini_header
from fruitfly_agent.interactive.terminal.io.text import terminal_columns, colors_enabled
from fruitfly_agent.interactive.terminal.io.theme import detect_theme
from fruitfly_agent.interactive.terminal.io.input import create_line_editor, read_field_line
from fruitfly_agent.interactive.terminal.io.live import InputInterrupted
from fruitfly_agent.interactive.terminal.io.controls import InputEnded
from fruitfly_agent.interactive.terminal.io.menu import (
    LineMenuInput, MenuAction, MenuInput, MenuRow, TerminalMenuRenderer,
    create_menu_input, navigate_menu,
)


class TerminalStartupFrontend:
    def __init__(self, *, input_stream: TextIO | None = None,
                 output_stream: TextIO | None = None, menu_input: MenuInput | None = None) -> None:
        self.input = input_stream or sys.stdin
        self.output = output_stream or sys.stdout
        self.editor = create_line_editor(self.input, self.output)
        self.menu_input = menu_input or create_menu_input(self.input, self.output, self.editor)
        self.renderer = TerminalMenuRenderer(self.output)
        self.renderer.numbered = isinstance(self.menu_input, LineMenuInput)
        self._input_lock = asyncio.Lock()
        self._refresh_wait = False

    @asynccontextmanager
    async def lend_input(self) -> AsyncIterator[None]:
        """Suspend startup polling while a host confirmation owns terminal input."""
        async with self._input_lock:
            try:
                yield
            finally:
                self._refresh_wait = True

    def run(self, snapshot: StartupSnapshot, *, notice: str = '') -> StartupAction:
        selected = 0 if snapshot.ready else 1
        reference_page = 0
        rows: tuple[MenuRow, ...] = (
            MenuRow('Retry connection' if notice.startswith('Startup failed') else 'Start session', ('Save staged settings before starting' if snapshot.save_before_start else '')
                    if snapshot.ready else 'Complete configuration first',
                    state='' if snapshot.ready else 'unavailable', value=snapshot.environment,
                    references=(('Diagnostic', notice),) if notice else ()),
            MenuRow('Configure'), MenuRow('Exit'),
            MenuRow('Projects', snapshot.working_directory),
        )
        actions: tuple[StartupAction, ...] = ('start', 'configure', 'exit', 'directory')
        if snapshot.saved_model:
            rows += (MenuRow('Start with saved configuration', snapshot.saved_model),)
            actions += ('start_saved',)
        if snapshot.reload_available:
            rows += (MenuRow('Reload configuration'),)
            actions += ('reload',)
        while True:
            self.renderer.render(title='FruitFlyAgent',
                subtitle=f'Model: {snapshot.model}\nEnvironment: {snapshot.environment}\n'
                    f'Session: {snapshot.session}\n' +
                    (f'Configuration: {snapshot.configuration_path}\n' if snapshot.configuration_path else '') + 'Status: ' +
                    ('Configuration complete · Connection not checked' if snapshot.ready else 'Configuration needs attention'),
                rows=rows,
                selected=selected, notice='\n'.join(snapshot.warnings), reference_page=reference_page,
                banner=render_mini_header(columns=terminal_columns(self.output), color=colors_enabled(self.output), theme=detect_theme(self.output)),
                instructions='↑↓ move · Enter select · q exit' if not self.renderer.numbered else
                    'Enter an option number; blank selects highlighted; q exits')
            try:
                event = self.menu_input.read_event()
            except (KeyboardInterrupt, InputInterrupted, InputEnded):
                return 'exit'
            selected, handled = navigate_menu(event, selected, len(rows))
            if handled:
                continue
            if event.action in {MenuAction.PAGE_UP, MenuAction.PAGE_DOWN}:
                reference_page = max(0, self.renderer.reference_page + (-1 if event.action == MenuAction.PAGE_UP else 1))
                continue
            if event.action in {MenuAction.BACK, MenuAction.QUIT}:
                return 'exit'
            if event.action == MenuAction.ACTIVATE:
                if selected == 0 and not snapshot.ready:
                    selected = 1
                    continue
                return actions[selected]

    def recover_configuration(self, problem: str) -> bool:
        """Offer a fresh load after the user repairs an unavailable source."""
        selected = 0
        reference_page = 0
        while True:
            self.renderer.render(
                title="Configuration could not be loaded",
                subtitle='Review the diagnostic below.' if self.renderer.ansi else problem,
                rows=(MenuRow("Reload configuration", references=(('Diagnostic', problem),) if self.renderer.ansi else ()), MenuRow("Exit")),
                selected=selected,
                reference_page=reference_page,
                instructions="Edit the source file, then reload. Esc or q exits.",
            )
            try:
                event = self.menu_input.read_event()
            except (KeyboardInterrupt, InputInterrupted, InputEnded):
                return False
            selected, handled = navigate_menu(event, selected, 2)
            if handled:
                continue
            if event.action in {MenuAction.PAGE_UP, MenuAction.PAGE_DOWN}:
                reference_page = max(0, self.renderer.reference_page + (-1 if event.action == MenuAction.PAGE_UP else 1))
                continue
            if event.action in {MenuAction.BACK, MenuAction.QUIT}:
                return False
            if event.action == MenuAction.ACTIVATE:
                return selected == 0

    def read_directory(self) -> str:
        return read_field_line(self.editor, 'Working directory (blank keeps current)').strip()

    async def wait_for_start(self, task: asyncio.Task[None], *, environment: str) -> bool:
        """Cancel the supplied startup task, then wait for its owner's cleanup."""
        started_at = time.monotonic()
        frames = ('⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏')
        frame = 0
        def render_wait() -> None:
            elapsed = time.monotonic() - started_at
            self.renderer.render(title='Starting session…',
                subtitle=f'{frames[frame % len(frames)]} Connecting · {environment} · {elapsed:.1f}s',
                rows=(), selected=0, instructions='Ctrl+C / Esc to cancel')
        render_wait()
        def cancel_start() -> None:
            # Repeated interrupts must not cancel the owner's cleanup a second time.
            if not task.done() and not task.cancelling():
                task.cancel()
        previous = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, lambda signum, frame: cancel_start())
        poll = getattr(self.menu_input, 'poll_event', None)
        try:
            while not task.done():
                if poll is None:
                    await asyncio.wait({task}, timeout=.1)
                else:
                    try:
                        async with self._input_lock:
                            if task.done():
                                break
                            if self._refresh_wait:
                                render_wait()
                                self._refresh_wait = False
                            event = await asyncio.to_thread(poll, .1)
                        if event.action in {MenuAction.BACK, MenuAction.QUIT}:
                            cancel_start()
                    except (KeyboardInterrupt, InputInterrupted, InputEnded):
                        cancel_start()
                if self.renderer.ansi and not task.done() and not self._input_lock.locked():
                    frame += 1
                    render_wait()
            try:
                await task
            except asyncio.CancelledError:
                return False
            return True
        finally:
            signal.signal(signal.SIGINT, previous)
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
