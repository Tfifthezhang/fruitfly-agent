"""Ensure document-driven stages never silently discard explicit inputs."""
import asyncio
from pathlib import Path
import unittest
from unittest.mock import patch

from fruitfly_agent.experiments.cli import parser
from fruitfly_agent.experiments.operations import step


class ResearchArgumentTests(unittest.TestCase):
    def test_research_rejects_overrides_before_opening_inputs(self):
        for options, field in [
            (['--fresh'], 'attempt'), (['--retry-unresolved'], 'attempt'),
            (['--position', '2'], 'position'), (['--position', '0'], 'position'),
            (['bundle.json'], 'inputs'), (['--study', 'test'], 'research.id'),
        ]:
            with self.subTest(options=options), patch.object(
                step.ResearchContext, 'resolve',
                side_effect=AssertionError('Overrides must be rejected before resolving the research document'),
            ) as resolve:
                args = parser().parse_args(['improvement', 'group', *options])
                with self.assertRaisesRegex(ValueError, field):
                    asyncio.run(step.dispatch(args, Path.cwd()))
                resolve.assert_not_called()

    def test_no_implicit_position_override_and_bundle_options_remain_available(self):
        cli = parser()
        args = cli.parse_args(['improvement', 'group'])
        self.assertFalse(hasattr(args, 'position'))
        explicit = cli.parse_args(['improvement', 'group', 'bundle.json', '--position', '2', '--fresh'])
        self.assertEqual((2, True, ['bundle.json']), (explicit.position, explicit.fresh, explicit.inputs))

    def test_document_attempt_and_position_reach_the_invocation(self):
        from types import SimpleNamespace
        context = SimpleNamespace(stage='group', inputs={}, settings={'position': 2, 'attempt': 'retry-unresolved'},
                                  branch='main', document=SimpleNamespace(root=Path.cwd(), research={'id': 'test'}))
        args = parser().parse_args(['improvement', 'group'])
        with patch.object(step.ResearchContext, 'resolve', return_value=context), \
                patch('fruitfly_agent.experiments.operations.research.dispatch', return_value={}) as perform, \
                patch('fruitfly_agent.run.improvement.configuration.presentation.record_result', return_value={}):
            asyncio.run(step.dispatch(args, Path.cwd()))
        invocation = perform.await_args.args[0]
        self.assertEqual((2, False, True), (invocation.position, invocation.fresh, invocation.retry_unresolved))

    def test_interrupted_report_identifies_checkpoint_without_publishing_a_batch(self):
        import json
        import tempfile
        from fruitfly_agent.experiments.operations import research

        async def interrupt(args, workspace, outputs, reporting):
            reporting['checkpoint'] = outputs.artifacts.put_bytes(b'{}').artifact_id
            raise asyncio.CancelledError

        with tempfile.TemporaryDirectory() as root, patch.object(research, '_dispatch', interrupt):
            args = parser().parse_args(['improvement', 'group', '--study', 'test', '--output-root', root])
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(research.dispatch(args, Path(root)))
            report, = Path(root).glob('runs/*/report.json')
            value = json.loads(report.read_text())
            self.assertEqual('interrupted', value['status'])
            self.assertTrue(value['checkpoint'].startswith('sha256:'))
            self.assertNotIn('bundle', value)
