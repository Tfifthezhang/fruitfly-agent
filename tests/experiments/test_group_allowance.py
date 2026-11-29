"""Group profiling accepts an independent invocation allowance."""
import tempfile
import unittest
from pathlib import Path

import yaml

from fruitfly_agent.run.improvement.configuration import ResearchDocument


class GroupAllowanceTests(unittest.TestCase):
    def test_group_seconds_reaches_existing_role_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'research.yaml'
            document = {
                'research': {'id': 'group-clock'},
                'stages': {'group': {'allowance': {'seconds': 73}}},
                'next': {'stage': 'group'},
            }
            path.write_text(yaml.safe_dump(document))
            projected = ResearchDocument(path).experiment('group')
            self.assertEqual(projected['execution']['organizer_seconds'], 73)

    def test_invalid_group_seconds_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'research.yaml'
            for value in (0, -1, True):
                path.write_text(yaml.safe_dump({
                    'research': {'id': 'group-clock'},
                    'stages': {'group': {'allowance': {'seconds': value}}},
                    'next': {'stage': 'group'},
                }))
                with self.subTest(value=value), self.assertRaises(ValueError):
                    ResearchDocument(path)
