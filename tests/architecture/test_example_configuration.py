"""Check the published examples through the same owners used by Run."""
import unittest

from fruitfly_agent.core.configuration_resources import decode_yaml
from fruitfly_agent.lab.catalog import builtin_catalog, configuration_surfaces, load_system_config
from tests.architecture.checks import ROOT


class ExampleConfigurationTests(unittest.TestCase):
    def test_grouping_study_components_use_registered_methods(self):
        directory = ROOT / 'examples/experiments/grouping'
        catalog = builtin_catalog()
        surfaces = configuration_surfaces(catalog)
        baseline = load_system_config(directory / 'runtime.example.yaml', catalog=catalog).select('baseline')
        self.assertEqual('causal_contrastive', baseline.component_settings['grouping']['settings']['method'])
        for path in directory.glob('*.example.yaml'):
            if path.name in ('research.example.yaml', 'runtime.example.yaml'):
                continue
            with self.subTest(file=path.name):
                example = decode_yaml(path.read_bytes())
                _, surface = surfaces[example['id']]
                self.assertEqual((surface.id, surface.role), (example['implementation'], example['role']))
                values = surface.normalize(example['parameters'])
                self.assertEqual(example['parameters']['settings']['method'], values['settings']['method'])

    def test_terminal_reference_matches_the_installed_commands(self):
        import re
        from dataclasses import replace
        from unittest.mock import Mock
        from fruitfly_agent.interactive.interaction.commands import CommandRouter
        from fruitfly_agent.interactive.terminal.bindings import TerminalBindings
        from fruitfly_agent.interactive.terminal.commands import TerminalCommandRegistry, effective_commands
        from fruitfly_agent.interactive.terminal.features.assembly import bind_commands

        registry = TerminalCommandRegistry()
        # The daily CLI adds workspace switching to the session bindings.
        bindings = replace(TerminalBindings.from_session(Mock()), change_directory=Mock())
        bind_commands(registry, bindings=bindings, configuration=bindings.configuration,
                      status=Mock(), cancel=Mock(), menu_scope=Mock(), input_stream=None,
                      output_stream=None, line_editor=None, write=Mock(), welcome=Mock(),
                      show_history=Mock(), browse_history=Mock())
        commands = effective_commands(CommandRouter().descriptions(), registry.descriptions())
        guide = ROOT / 'fruitfly_agent/interactive/terminal/COMMANDS.md'
        documented = set(re.findall(r'`/([a-z][a-z-]*)', guide.read_text(encoding='utf-8')))
        self.assertEqual({item.name for item in commands}, documented)

    def test_grouping_document_selects_offline_import_before_grouping(self):
        from fruitfly_agent.run.improvement.configuration import ResearchDocument
        document = ResearchDocument(ROOT / 'examples/experiments/grouping/research.example.yaml')
        self.assertEqual('import', document.next['stage'])
        pool = document.settings('import')['publish_as']
        self.assertEqual([{'artifact': pool}], document.settings('group')['inputs']['batches'])
