"""Responsive and ANSI-safe terminal welcome rendering."""

from __future__ import annotations

import unittest
from dataclasses import replace

from fruitfly_agent.interactive.contracts.models import InteractiveStatus
from fruitfly_agent.interactive.terminal.io.text import cell_width, truncate_cells
from fruitfly_agent.interactive.terminal.rendering.welcome import render_welcome


class TerminalTextTest(unittest.TestCase):
    def test_cell_width_handles_wide_and_combining_text(self) -> None:
        self.assertEqual(cell_width("AＷe\u0301🙂"), 6)

    def test_truncate_cells_obeys_the_rendered_width_budget(self) -> None:
        value = truncate_cells("abＨｉ", 5)

        self.assertEqual(value, "abＨ…")
        self.assertEqual(cell_width(value), 5)


class WelcomeRenderingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.status = InteractiveStatus(
            model="offline-model-with-a-deliberately-long-suffix",
            working_directory="/Users/example/research/FruitFlyAgent",
            session_path="session.jsonl",
            message_count=3,
            tool_names=("read", "bash", "edit"),
            mechanisms=("WorkingMemoryReducer", "HookRegistry"),
        )

    def test_wide_layout_has_compact_brand_and_runtime_context(self):
        rendered = self._render(120)
        self.assertIn('◉ ▄▄▄ ◉', rendered)
        self.assertIn('F R U I T F L Y', rendered)
        self.assertIn('FruitFlyAgent v0.1', rendered)
        self.assertIn('Runtime', rendered)
        self.assertIn('resumed · 3 messages', rendered)
        self.assertIn('/config', rendered)
        self.assertIn('/resume', rendered)
        self.assertIn('/help', rendered)
        self.assertNotIn('WorkingMemoryReducer', rendered)
        self.assertNotIn('HookRegistry', rendered)
        self._assert_fits(rendered, 108)

    def test_standard_eighty_column_layout_uses_two_columns(self):
        rendered = self._render(80)
        self.assertIn('◉ ▄▄▄ ◉', rendered)
        self.assertIn('┬', rendered)
        self.assertIn('/model', rendered)
        self.assertIn('/context', rendered)
        self.assertIn('FruitFlyAgent v0.1', rendered)
        self._assert_fits(rendered, 79)

    def test_portrait_card_pairs_full_fly_with_commands_above_runtime(self):
        for columns in (56, 60, 73, 79):
            with self.subTest(columns=columns):
                rendered = self._render(columns)
                header, details = rendered.split('Runtime')
                self.assertIn('◉ ▄▄▄ ◉', header)
                self.assertIn('F R U I T F L Y', header)
                self.assertIn('Quick commands', header)
                self.assertIn('/help', header)
                values = ''.join(row.strip('│ ') for row in details.splitlines())
                self.assertIn(self.status.model, values)
                self.assertIn(self.status.working_directory, details)
                self._assert_fits(rendered, columns - 1)

    def test_narrow_layout_is_width_safe(self):
        rendered = self._render(44)
        self.assertIn('✦ FruitFlyAgent', rendered)
        self.assertIn('◉ ▄▄▄ ◉', rendered)
        self.assertIn('offline-model', rendered)
        self._assert_fits(rendered, 43)

    def test_prompt_identity_is_visible_without_internal_hash(self):
        self.status = replace(self.status, prompt_label='Assistant default', prompt_hash='sha256:1234567890abcdef')
        for width in (44, 120):
            rendered = self._render(width)
            self.assertIn('Assistant default', rendered)
            self.assertNotIn('sha256:', rendered)
            self._assert_fits(rendered, width - 1)

    def test_every_width_keeps_a_fly_variant_and_fits_without_clipping(self):
        from fruitfly_agent.interactive.terminal.io.text import strip_sgr
        for columns in range(8, 131):
            with self.subTest(columns=columns):
                rendered = self._render(columns)
                self.assertTrue(any(mark in rendered for mark in ('◉█◉', '◉═█═◉', '◉ ▄▄▄ ◉')))
                self._assert_fits(rendered, columns - 1)
                colored = render_welcome(self.status, columns=columns, terminal_ui=True, color=True)
                self.assertEqual(strip_sgr(colored), rendered)

    def test_long_local_and_remote_locations_remain_complete(self):
        from fruitfly_agent.interactive.contracts.models import InteractiveExecutionEnvironment
        local = '/local/' + 'long-directory/' * 10
        remote = '/remote/' + 'nested-directory/' * 10
        self.status = replace(self.status, working_directory=local,
            execution_environment=InteractiveExecutionEnvironment('SSH', remote, 'server.example:2222'))
        for columns in (8, 24, 44, 82, 130):
            rendered = self._render(columns)
            # Each card row has a left brand column; read only the right column.
            content = ''.join(line.split('│')[-2] if columns >= 82 and '│' in line else line
                              for line in rendered.splitlines())
            compact = ''.join(content.split())
            for location in (local, remote, 'server.example:2222'):
                self.assertIn(location, compact)
            self._assert_fits(rendered, columns - 1)

    def test_non_terminal_output_preserves_the_plain_startup_contract(self) -> None:
        rendered = render_welcome(
            self.status,
            columns=120,
            terminal_ui=False,
            color=True,
        )

        self.assertEqual(
            rendered,
            "FruitFlyAgent interactive · offline-model-with-a-deliberately-long-suffix\n"
            "  workspace: /Users/example/research/FruitFlyAgent\n"
            "  execution: Unavailable\n"
            "Type a task, or /config for settings and /help for commands.\n",
        )
        self.assertNotIn("\x1b", rendered)

    def test_color_is_optional_and_does_not_change_content(self) -> None:
        plain = self._render(120)
        colored = render_welcome(
            self.status,
            columns=120,
            terminal_ui=True,
            color=True,
        )

        self.assertNotIn("\x1b", plain)
        self.assertIn("\x1b[91m◉", colored)
        self.assertIn("\x1b[36m", colored)

    def _render(self, columns: int) -> str:
        return render_welcome(
            self.status,
            columns=columns,
            terminal_ui=True,
            color=False,
        )

    def _assert_fits(self, rendered: str, width: int) -> None:
        self.assertTrue(
            all(cell_width(line) <= width for line in rendered.splitlines()),
            rendered,
        )


if __name__ == "__main__":
    unittest.main()
