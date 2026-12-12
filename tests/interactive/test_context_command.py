"""Recorded capacity, uncertainty and reserve remain honest in every layout."""
from dataclasses import replace
from types import SimpleNamespace
import unittest

from fruitfly_agent.interactive.contracts.commands import InteractiveCommand
from fruitfly_agent.interactive.contracts.models import InteractiveStatus
from fruitfly_agent.interactive.interaction.commands import CommandRouter
from fruitfly_agent.interactive.terminal.io.text import cell_width, strip_sgr
from fruitfly_agent.interactive.terminal.io.theme import Theme
from fruitfly_agent.interactive.terminal.rendering.panels import render_command_panel


class ContextCommandTests(unittest.TestCase):
    def status(self, **changes):
        return replace(InteractiveStatus('current', '/workspace', 'session', 18, (), (), context_window=200000,
            output_reserve=16000, estimated_input_tokens=42200, estimate_model='current', compaction_count=1), **changes)

    def result(self, **changes):
        return CommandRouter().execute(InteractiveCommand('context'), SimpleNamespace(status=self.status(**changes)))

    def test_input_and_output_reserve_have_separate_denominators(self):
        result = self.result()
        rows = dict(result.panel.sections[0].rows)
        self.assertEqual(rows['Input'], '~42,200')
        self.assertEqual(rows['Available after reserve'], '~141,800')
        self.assertEqual(rows['Input / window'], '21.1%')
        self.assertEqual(rows['Input / input capacity'], '22.9%')
        self.assertIn('excludes unsent input', result.text)
        self.assertIn('Not enabled', result.text)
        self.assertEqual((42200, 200000, 16000),
            (result.panel.meter.value, result.panel.meter.capacity, result.panel.meter.reserve))

    def test_unknown_other_model_and_zero_values_are_distinct(self):
        unknown = self.result(estimate_model='other')
        self.assertIsNone(unknown.panel.meter.value)
        self.assertNotIn('#', render_command_panel(unknown.panel))
        reported = self.result(estimate_model='other', last_input_tokens=0, receipt_model='current')
        self.assertEqual(reported.panel.meter.value, 0)
        self.assertFalse(reported.panel.meter.estimated)
        self.assertIn('reported; last request', reported.text)
        reserve = self.result(output_reserve=0, max_output_tokens=1000)
        self.assertEqual(reserve.panel.meter.reserve, 0)
        self.assertEqual(dict(reserve.panel.sections[0].rows)['Output reserve'], '0')
        self.assertIsNone(self.result(context_window=0).panel.meter.capacity)

    def test_overflow_is_visible_but_never_overflows_layout_and_plain_segments_remain_distinct(self):
        for tokens in (0, 42200, 180000, 217000):
            result = self.result(estimated_input_tokens=tokens)
            for width in (12, 38, 54, 80, 120):
                for depth in ('none', 'ansi16', 'ansi256', 'truecolor'):
                    with self.subTest(tokens=tokens, width=width, depth=depth):
                        theme = Theme(depth)
                        text = render_command_panel(result.panel, columns=width, color=depth != 'none', theme=theme)
                        self.assertTrue(all(cell_width(line) < width for line in text.splitlines()))
                        if depth == 'none':
                            self.assertNotIn('\x1b', text)
            if tokens == 217000:
                self.assertIn('108.5%', result.text)
        normal = render_command_panel(self.result().panel)
        self.assertIn('#', normal)
        self.assertIn(':', normal)
        self.assertIn('·', normal)
        self.assertIn('■', render_command_panel(self.result().panel, color=True))

    def test_visual_primitives_bound_bad_values_and_preserve_color_independent_content(self):
        for segments in (((2., 'error'), (1., 'muted')), ((-.1, 'brand'), (.5, 'muted')),
                         ((float('nan'), 'brand'), (.2, 'muted'))):
            for width in (0, 1, 30):
                for depth in ('none', 'truecolor'):
                    bar = Theme(depth).meter_bar(segments, width=width)
                    self.assertEqual(cell_width(bar), width)
        for width in (12, 54, 80):
            plain = Theme('none').box_card('Overview', (('Details', ('Fullwidth ＡＢＣ ' * 8,)),), width=width)
            colored = Theme('truecolor').box_card('Overview', (('Details', ('Fullwidth ＡＢＣ ' * 8,)),), width=width)
            self.assertEqual(plain, [strip_sgr(line) for line in colored])
            self.assertTrue(all(cell_width(line) <= width for line in colored))
