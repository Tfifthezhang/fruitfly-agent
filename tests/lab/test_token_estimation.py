"""Reference the original character heuristic independently of its fast paths."""
import unittest
from unittest.mock import patch

from fruitfly_agent.core.data_model import UserMessage
from fruitfly_agent.lab.context_manager.measurement.budget import MeasurementService
from fruitfly_agent.lab.context_manager.measurement.methods.heuristic.estimator import (
    count_cjk_chars, estimate_tokens,
)
from fruitfly_agent.lab.context_manager.reduction import LayeredCompactionReducer
from tests.support.compaction import mounted_history, snapshot


class EstimationTests(unittest.IsolatedAsyncioTestCase):
    def test_unicode_ranges_and_rounding(self):
        ranges = ((0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0x3000, 0x303F),
                  (0xFF00, 0xFFEF), (0x3040, 0x30FF), (0xAC00, 0xD7AF))
        samples = ['', 'a' * 200000, '日あ한漢，🙂abc', 'x' * 3 + '中文' * 3500]
        samples.extend(chr(v + d) for pair in ranges for v in pair for d in (-1, 0, 1))
        meter = MeasurementService()
        for text in samples:
            n = sum(any(lo <= ord(ch) <= hi for lo, hi in ranges) for ch in text)
            self.assertEqual(n, count_cjk_chars(text))
            expected = n + (len(text) - n + 3) // 4
            self.assertEqual(expected, estimate_tokens(text))
            self.assertEqual(expected, meter.tokens_from_units(sum(meter.text_units(t)
                             for t in (text[:1], text[1:4], text[4:]))))

    async def test_unchanged_projection_is_sized_once(self):
        history, registry = mounted_history()
        self.addCleanup(registry.close)
        reducer = LayeredCompactionReducer(history=history)
        with patch.object(reducer, 'estimate', wraps=reducer.estimate) as estimate:
            self.assertIsNone(await reducer.check_budget(snapshot([UserMessage('small')])))
            self.assertEqual(1, estimate.call_count)
