"""Generic option-menu behavior for startup configuration."""

from __future__ import annotations

import io
import os
import re
import unittest
from unittest.mock import patch

from fruitfly_agent.interactive.terminal.io.menu import LineMenuInput, MenuAction, MenuEvent, MenuRow, MenuHelp, RawTerminalMenuInput, TerminalMenuRenderer, navigate_menu
from fruitfly_agent.interactive.terminal.io.screen import transient_screen
from tests.support.terminal import ScriptedLines, TtyStringIO


class MenuInputTest(unittest.TestCase):
    def test_responsive_details_are_pageable_complete_and_keep_focus_on_resize(self):
        from fruitfly_agent.interactive.terminal.io.text import cell_width, strip_sgr
        rows = tuple(MenuRow(f'Choice {i}', section='Options', help=MenuHelp(f'Choice {i}',
            '\n'.join(f'Explanation paragraph {number}.' for number in range(30)), status='Ready',
            facts=(('Limit', '42'),), note='Final detail remains accessible.')) for i in range(20))
        with patch.dict(os.environ, {'TERM': 'xterm-256color', 'NO_COLOR': '1'}, clear=True):
            output = TtyStringIO()
            renderer = TerminalMenuRenderer(output)
            for columns, height in ((100, 24), (100, 12), (60, 24), (38, 18), (24, 10), (160, 24)):
                with self.subTest(columns=columns, height=height), patch('os.get_terminal_size',
                        return_value=os.terminal_size((columns, height))):
                    frames = []
                    for page in range(80):
                        offset = len(output.getvalue())
                        renderer.render(title='Choices', subtitle='Browse', rows=rows, selected=15,
                            help_panel=True, breadcrumb=('Settings', 'Choices'), status_badge='Unsaved draft')
                        frame = strip_sgr(re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output.getvalue()[offset:]))
                        frames.append(frame)
                        self.assertIn('❯ Choice 15', frame)
                        self.assertLessEqual(len(frame.splitlines()), height)
                        self.assertTrue(all(cell_width(line) < columns for line in frame.splitlines()))
                        self.assertNotIn('\x1b[2J', output.getvalue()[offset:])
                        if renderer.detail_page == renderer.detail_pages - 1:
                            break
                        renderer.scroll_details(MenuEvent(MenuAction.PAGE_DOWN))
                    self.assertIn('Final detail remains', ''.join(frames))
                    self.assertIn('Limit: 42', ''.join(frames))
                    renderer.detail_page = 0

    def test_help_follows_focus_and_reserves_a_stable_footer_on_empty_rows(self):
        with patch.dict(os.environ, {'TERM': 'xterm-256color', 'NO_COLOR': '1'}, clear=True), patch(
                'os.get_terminal_size', return_value=os.terminal_size((60, 24))):
            output = TtyStringIO()
            renderer = TerminalMenuRenderer(output)
            rows = (MenuRow('First', marker='●', help=MenuHelp('First', 'First explanation.')),
                    MenuRow('Second', marker='○', help=MenuHelp('Second', 'Second explanation.')),
                    MenuRow('Back'))
            frames = []
            for selected in range(3):
                offset = len(output.getvalue())
                renderer.render(title='Choices', subtitle='', rows=rows, selected=selected, help_panel=True)
                frames.append(output.getvalue()[offset:])
            self.assertIn('First explanation.', frames[0])
            self.assertNotIn('Second explanation.', frames[0])
            self.assertIn('Second explanation.', frames[1])
            self.assertNotIn('First explanation.', frames[1])
            self.assertIn('● First', frames[1])  # Browsing does not change selection.
            self.assertEqual([len(f.splitlines()) for f in frames], [24, 24, 24])
            self.assertEqual(len({next(i for i, line in enumerate(f.splitlines()) if line.startswith('│ ' + '─'))
                                  for f in frames}), 1)

    def test_help_is_opt_in_and_numbered_fallback_keeps_complete_explanations(self):
        explanation = 'Inspect this choice before making a decision. ' * 12
        rows = (MenuRow('Choice', help=MenuHelp('Choice', explanation)), MenuRow('Back'))
        output = io.StringIO()
        renderer = TerminalMenuRenderer(output)
        renderer.render(title='Choices', subtitle='', rows=rows, selected=0)
        self.assertNotIn('Inspect this', output.getvalue())
        offset = len(output.getvalue())
        renderer.render(title='Choices', subtitle='', rows=rows, selected=0, help_panel=True)
        frame = output.getvalue()[offset:]
        self.assertIn('> 1. Choice', frame)
        self.assertIn('2. Back', frame)
        self.assertIn(' '.join(explanation.split()), ' '.join(frame.split()))

    def test_small_help_menu_keeps_focus_notice_and_field_within_the_screen(self):
        from fruitfly_agent.interactive.terminal.io.text import cell_width
        for columns, height in ((38, 18), (60, 24), (24, 12)):
            for no_color in (False, True):
                with self.subTest(columns=columns, height=height, no_color=no_color), patch.dict(os.environ,
                        {'TERM': 'xterm-256color', **({'NO_COLOR': '1'} if no_color else {})}, clear=True), patch(
                        'os.get_terminal_size', return_value=os.terminal_size((columns, height))):
                    output = TtyStringIO()
                    renderer = TerminalMenuRenderer(output)
                    rows = tuple(MenuRow(f'Field {i}', section='Settings',
                        help=MenuHelp(f'Field {i}', 'Fullwidth ＡＢＣＤＥＦ and a long explanation. ' * 4)) for i in range(30))
                    renderer.render(title='Settings', subtitle='Choose a value', rows=rows,
                        selected=25, notice='Invalid value', help_panel=True)
                    offset = len(output.getvalue())
                    renderer.begin_input('Field 25\nCurrent: 2\nType: integer\nRange: 1–20')
                    frame = output.getvalue()[offset:]
                    plain = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', frame)
                    self.assertIn('❯ Field 25', plain)
                    self.assertIn('Field 25', plain.split('─' * (columns - 5 if columns >= 55 else columns - 1))[1])
                    self.assertLessEqual(len(plain.splitlines()), height)
                    self.assertTrue(all(cell_width(line) <= columns - 1 for line in plain.splitlines()))
                    if no_color:
                        self.assertNotRegex(frame, r'\x1b\[[0-9;]*m')
                    else:
                        self.assertIn('\x1b[38;5;245m', frame)

    def test_labels_stand_out_from_descriptions_references_and_navigation(self):
        with patch.dict(os.environ, {'TERM': 'xterm-256color'}, clear=True):
            output = TtyStringIO()
            TerminalMenuRenderer(output).render(title='Choose', subtitle='Page explanation',
                rows=(MenuRow('Focused'), MenuRow('Algorithm', 'Algorithm explanation', depth=1,
                    references=(('Guide', 'README.md'),))),
                selected=0, instructions='Esc back')
        text = output.getvalue()
        self.assertIn('\x1b[1;39m    Algorithm\x1b[0m', text)
        for value in ('Page explanation', '       Algorithm explanation',
                      '       Guide: README.md', 'Esc back'):
            self.assertIn(f'\x1b[38;5;245m{value}\x1b[0m', text)

    def test_expanded_references_page_within_a_small_terminal(self):
        with patch.dict(os.environ, {'TERM': 'xterm-256color', 'NO_COLOR': '1'}, clear=True), patch(
                'os.get_terminal_size', return_value=os.terminal_size((38, 18))):
            output = TtyStringIO()
            renderer = TerminalMenuRenderer(output)
            rows = (MenuRow('Parent'), MenuRow('Details', depth=1, section='Algorithms',
                references=tuple((f'Reference {i}', f'path-{i}') for i in range(20))), MenuRow('Back'))
            frames = []
            for page in range(20):
                offset = len(output.getvalue())
                renderer.render(title='Choose', subtitle='Explanation', rows=rows, selected=1, reference_page=page)
                frame = output.getvalue()[offset:]
                frames.append(frame)
                self.assertIn('❯   Details', frame)
                self.assertLessEqual(len(frame.splitlines()), 18)
                if renderer.reference_page < page:
                    break
            for i in range(20):
                self.assertIn(f'Reference {i}: path-{i}', ''.join(frames))
            self.assertIn('PageUp/PageDown', frames[0])

    def test_algorithm_references_wrap_without_truncation_or_extra_selection_indices(self):
        path = 'fruitfly_agent/lab/context_manager/augmentation/information/file_memory/learned.py'
        for color in (False, True):
            with self.subTest(color=color), patch.dict(os.environ, {'TERM': 'xterm-256color',
                    **({} if color else {'NO_COLOR': '1'})}, clear=True), patch(
                    'os.get_terminal_size', return_value=os.terminal_size((38, 24))):
                output = TtyStringIO()
                renderer = TerminalMenuRenderer(output)
                renderer.render(title='Algorithms', subtitle='', selected=0, rows=(
                    MenuRow('Memory', 'Learn from verified practice.', marker='●', depth=1,
                        references=(('Implementation',path),)), MenuRow('Back')))
                plain = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output.getvalue())
                self.assertIn(path, ''.join(plain.split()))
                self.assertIn('❯   ● Memory', plain)
                self.assertNotIn('…', plain.split('  Back')[0])
                self.assertLessEqual(len(plain.splitlines()),24)

    def test_ansi_hierarchy_distinguishes_focus_enabled_and_changed_without_numbers(self):
        for background in ('15;0', '0;15'):
            for no_color in (False, True):
                with self.subTest(background=background, no_color=no_color), patch.dict(os.environ,
                    {'TERM': 'xterm-256color', 'COLORFGBG': background,
                     **({'NO_COLOR': '1'} if no_color else {})}, clear=True):
                    output = TtyStringIO()
                    renderer = TerminalMenuRenderer(output)
                    renderer.render(title='Context', subtitle='', selected=1, rows=(
                        MenuRow('Enabled capability', marker='[✓]', section='Context augmentation', state='enabled'),
                        MenuRow('Disabled capability', marker='[ ]', section='Context augmentation'),
                        MenuRow('Selected algorithm', marker='●', depth=1, section='Context reduction', state='selected', changed=True)))
                    text = output.getvalue()
                    plain = re.sub(r'\x1b\[[0-9;]*m', '', text)
                    self.assertIn('❯ [ ] Disabled capability', plain)
                    self.assertIn('[✓] Enabled capability', plain)
                    self.assertIn('  ● Selected algorithm · Modified', plain)
                    self.assertEqual(plain.count('Context augmentation'), 1)
                    self.assertNotRegex(plain, r'\d+\. ')
                    if no_color:
                        self.assertNotRegex(text, r'\x1b\[[0-9;]*m')
                    else:
                        self.assertIn('\x1b[38;5;' + ('29' if background == '0;15' else '78') + 'm[✓]', text)
                        self.assertIn('\x1b[1;38;5;' + ('130' if background == '0;15' else '179') + 'm', text)
                        self.assertIn('\x1b[38;5;' + ('136' if background == '0;15' else '179') + 'm · Modified', text)

    def test_small_terminal_keeps_focused_row_and_section_visible_during_inline_input(self):
        output = TtyStringIO()
        with patch.dict(os.environ, {'TERM': 'xterm-256color', 'NO_COLOR': '1'}, clear=True), patch(
            'os.get_terminal_size', return_value=os.terminal_size((38, 18))):
            renderer = TerminalMenuRenderer(output)
            rows = tuple(MenuRow(f'Field {i}', 'Field description', depth=1, section='Algorithm parameters') for i in range(30))
            renderer.render(title='Improvement', subtitle='Draft', rows=rows, selected=25)
            start = len(output.getvalue())
            renderer.begin_input('Field 25\nCurrent: 2\nType: integer\nRange: 1–20')
        frame = output.getvalue()[start:]
        self.assertIn('Improvement', frame)
        self.assertIn('❯   Field 25', frame)
        self.assertIn('Algorithm parameters', frame)
        self.assertIn('Current: 2', frame)
        self.assertNotIn('Field 0\n', frame)
        self.assertLessEqual(len(frame.splitlines()), 18)

    def test_numbered_fallback_numbers_actions_and_keeps_section_headings_unnumbered(self):
        output = io.StringIO()
        TerminalMenuRenderer(output).render(title='Context', subtitle='', selected=1, rows=(
            MenuRow('One', section='Context augmentation'), MenuRow('Two', section='Context reduction')))
        text = output.getvalue()
        self.assertIn('1. One', text)
        self.assertIn('> 2. Two', text)
        self.assertNotIn('1. Context augmentation', text)
        self.assertNotIn('\x1b', text)

    @unittest.skipUnless(os.name == 'posix', 'POSIX terminal control')
    def test_bounded_menu_read_restores_terminal_on_timeout_and_input(self):
        import termios
        master, slave = os.openpty()
        try:
            with os.fdopen(os.dup(slave), 'r') as stream:
                reader = RawTerminalMenuInput(stream)
                original = termios.tcgetattr(slave)
                # macOS may set PENDIN when restoring canonical input. It is
                # kernel queue state, not a changed input/echo mode.
                original[3] &= ~getattr(termios, 'PENDIN', 0)
                def restored():
                    values = termios.tcgetattr(slave)
                    values[3] &= ~getattr(termios, 'PENDIN', 0)
                    return values
                self.assertEqual(reader.poll_event(.01).action, MenuAction.IGNORE)
                self.assertEqual(restored(), original)
                os.write(master, b'\x1b[B')
                self.assertEqual(reader.poll_event(.1).action, MenuAction.DOWN)
                self.assertEqual(restored(), original)
        finally:
            os.close(master)
            os.close(slave)

    def test_shared_navigation_wraps_and_rejects_invalid_numbered_choices(self) -> None:
        for event, selected, expected in (
            (MenuEvent(MenuAction.UP), 0, (2, True)),
            (MenuEvent(MenuAction.DOWN), 2, (0, True)),
            (MenuEvent(MenuAction.ACTIVATE, 1), 0, (1, False)),
            (MenuEvent(MenuAction.ACTIVATE, -1), 1, (1, True)),
            (MenuEvent(MenuAction.ACTIVATE, 3), 1, (1, True)),
            (MenuEvent(MenuAction.BACK), 1, (1, False)),
        ):
            with self.subTest(event=event, selected=selected):
                self.assertEqual(expected, navigate_menu(event, selected, 3))

    def test_raw_terminal_keys_map_to_generic_actions(self) -> None:
        for key, action in (
            (b"\x1b[A", MenuAction.UP),
            (b"\x1b[B", MenuAction.DOWN),
            (b" ", MenuAction.TOGGLE),
            (b"\r", MenuAction.ACTIVATE),
            (b"x", MenuAction.IGNORE),
        ):
            with self.subTest(key=key):
                self.assertEqual(RawTerminalMenuInput.decode(key).action, action)

    def test_redirected_input_accepts_numbered_options(self) -> None:
        reader = LineMenuInput(ScriptedLines("3"))

        event = reader.read_event()

        self.assertEqual(event.action, MenuAction.ACTIVATE)
        self.assertEqual(event.index, 2)

    def test_renderer_only_knows_generic_rows(self) -> None:
        output = io.StringIO()
        renderer = TerminalMenuRenderer(output)

        renderer.render(
            title="Choose",
            subtitle="Injected data",
            rows=(
                MenuRow("Alpha", "First", marker="[x]"),
                MenuRow("Beta", "Second"),
            ),
            selected=1,
        )

        rendered = output.getvalue()
        self.assertIn("  1. [x] Alpha", rendered)
        self.assertIn("> 2. Beta", rendered)
        self.assertNotIn("\x1b", rendered)

    def test_transient_screen_restores_main_buffer(self) -> None:
        input_stream = TtyStringIO()
        output = TtyStringIO()

        with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True):
            with transient_screen(input_stream, output):
                output.write("menu")

        rendered = output.getvalue()
        self.assertTrue(rendered.startswith("\x1b[?1049h\x1b[2J\x1b[H"))
        self.assertIn("menu", rendered)
        self.assertTrue(rendered.endswith("\x1b[0m\x1b[?1049l"))


if __name__ == "__main__":
    unittest.main()
