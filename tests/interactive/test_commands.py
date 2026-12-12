"""Local command routing stays independent from terminal I/O."""

from __future__ import annotations

import unittest

from fruitfly_agent.interactive.interaction.commands import HELP_TEXT, CommandRouter, parse_command
from fruitfly_agent.interactive.contracts.commands import CommandResult, InteractiveCommand
from fruitfly_agent.interactive.contracts.events import RunStarted
from fruitfly_agent.interactive.contracts.models import InteractiveMechanism, InteractiveStatus


class _Context:
    status = InteractiveStatus(
        model="offline-model",
        working_directory="/workspace",
        session_path="session.jsonl",
        message_count=2,
        tool_names=("read", "bash"),
        mechanisms=("compaction", "memory"),
        mechanism_details=(
            InteractiveMechanism("compaction", "context", "Compaction", display_section="reduction"),
            InteractiveMechanism("memory", "context", "File memory", display_section="augmentation"),
        ),
    )

    def __init__(self) -> None:
        self.events = [
            RunStarted(
                run_id="abcdefgh1234",
                sequence=1,
                prompt="hello",
                model="offline-model",
                message_count=1,
            )
        ]

    def trace(self, limit: int = 12):
        return self.events[-limit:]


class CommandRouterTest(unittest.TestCase):
    def test_permission_inspection_and_help_do_not_revoke_grants(self):
        from dataclasses import replace
        from types import SimpleNamespace
        from unittest.mock import Mock
        clear = Mock()
        host = SimpleNamespace(status=replace(self.context.status, permission_grants=2,
            permission_read_roots=('/workspace',), local_execution_approved=True), clear_authorizations=clear)
        result = self.router.execute(InteractiveCommand('permissions'), host)
        self.assertIn(('Temporary approvals', '2'), result.panel.sections[0].rows)
        self.assertIn(('Configured read roots', '/workspace'), result.panel.sections[0].rows)
        clear.assert_not_called()
        self.assertNotIn('/permissions', self.router.execute(InteractiveCommand('help'), host).text)
        self.assertIn('/permissions', self.router.execute(InteractiveCommand('help', ('all',)), host).text)
        self.assertIn('usage:', self.router.execute(InteractiveCommand('permissions', ('bad',)), host).text)
        clear.assert_not_called()
        self.assertIn('cleared', self.router.execute(InteractiveCommand('permissions', ('clear',)), host).text)
        clear.assert_called_once()

    def setUp(self) -> None:
        self.context = _Context()
        self.router = CommandRouter()

    def test_help_separates_diagnostics_and_expands_registered_usage(self):
        normal = self.router.execute(InteractiveCommand('help'), self.context)
        self.assertNotIn('/trace', normal.text)
        self.assertIsNotNone(normal.panel)
        all_commands = self.router.execute(InteractiveCommand('help', ('all',)), self.context)
        self.assertIn('/trace', all_commands.text)
        detail = self.router.execute(InteractiveCommand('help', ('trace',)), self.context)
        self.assertIn('/trace [N]', detail.text)
        alias = self.router.execute(InteractiveCommand('help', ('quit',)), self.context)
        self.assertIn('unknown command: /quit', alias.text)

    def test_parser_preserves_arguments_and_leaves_quit_unregistered(self) -> None:
        self.assertEqual(
            parse_command("/trace 5"),
            InteractiveCommand(name="trace", arguments=("5",)),
        )
        self.assertEqual(parse_command("/quit"), InteractiveCommand(name="quit")
        )
        self.assertIn("unknown command", self.router.execute(parse_command("/quit"), self.context).text)
        self.assertIsNone(parse_command("plain prompt"))

    def test_absolute_path_is_prompt_content_not_a_command(self) -> None:
        prompt = (
            "/Users/researcher/Documents/annual-report.docx, "
            "Does this table have any obvious problems now?"
        )

        self.assertIsNone(parse_command(prompt))

    def test_builtin_commands_return_typed_results(self) -> None:
        status = self.router.execute(
            InteractiveCommand(name="status"),
            self.context,
        )
        lab = self.router.execute(InteractiveCommand(name="context"), self.context)
        trace = self.router.execute(
            InteractiveCommand(name="trace", arguments=("1",)),
            self.context,
        )

        self.assertIn("Model: offline-model", status.text)
        self.assertEqual(lab.panel.title, "Context")
        self.assertIn("Context", lab.text)
        self.assertIn("Reduction: Compaction", lab.text)
        self.assertIn("Augmentation: File memory", lab.text)
        self.assertIn(("read", "Enabled"), next(section.rows for section in status.panel.sections if section.category == "tools"))
        self.assertNotIn("Model-facing tools", lab.text)
        self.assertNotIn("  - read", lab.text)
        self.assertEqual(trace.text, "  1 run_started run=abcdefgh\n")
        self.assertFalse(status.should_exit)

    def test_context_exposes_all_context_manager_phases(self) -> None:
        class ContextManagerContext(_Context):
            status = InteractiveStatus(
                model="offline-model",
                working_directory="/workspace",
                session_path="session.jsonl",
                message_count=0,
                tool_names=(),
                mechanisms=("information-context", "rlm-ipython"),
                mechanism_details=(
                    InteractiveMechanism(
                        "information-context",
                        "context",
                        "Information context",
                        "online",
                        "context",
                        "augmentation",
                        "augmentation",
                    ),
                    InteractiveMechanism(
                        "rlm-ipython",
                        "context",
                        "Programmatic Context (RLM)",
                        "online",
                        "context",
                        "externalization",
                        "externalization",
                    ),
                ),
            )

        result = self.router.execute(
            InteractiveCommand(name="context"), ContextManagerContext()
        )

        self.assertIn("Context", result.text)
        self.assertIn("Augmentation: Information context", result.text)
        self.assertNotIn("Selection", result.text)
        self.assertIn(
            "Externalization: Programmatic Context (RLM)",
            result.text,
        )
        self.assertIn("Reduction: Not enabled", result.text)

    def test_invalid_and_unknown_commands_keep_existing_messages(self) -> None:
        invalid = self.router.execute(
            InteractiveCommand(name="trace", arguments=("many",)),
            self.context,
        )
        unknown = self.router.execute(
            InteractiveCommand(name="missing"),
            self.context,
        )

        self.assertEqual(invalid.text, "usage: /trace [N]\n")
        self.assertEqual(
            unknown.text,
            "unknown command: /missing; use /help\n",
        )
        self.assertNotIn("/steer", HELP_TEXT)
        self.assertNotIn("/candidates", HELP_TEXT)
        self.assertNotIn("/candidate ID", HELP_TEXT)
        self.assertNotIn("/improvement [TEXT]", HELP_TEXT)
        self.assertEqual(
            self.router.execute(InteractiveCommand(name="steer"), self.context).text,
            "unknown command: /steer; use /help\n",
        )

    def test_custom_handler_can_extend_without_changing_frontend(self) -> None:
        router = CommandRouter(
            {
                "clear": lambda command, context: CommandResult(
                    text="cleared\n"
                )
            }
        )

        result = router.execute(
            InteractiveCommand(name="clear"),
            self.context,
        )

        self.assertEqual(result, CommandResult(text="cleared\n"))

    def test_config_has_a_clear_embedded_frontend_fallback(self) -> None:
        result = self.router.execute(InteractiveCommand("config"), self.context)

        self.assertIn("unavailable", result.text)

    def test_resume_has_help_and_an_embedded_frontend_fallback(self) -> None:
        result = self.router.execute(InteractiveCommand("resume"), self.context)

        self.assertIn("/resume [PATH]", HELP_TEXT)
        self.assertIn("session picker is unavailable", result.text)

    def test_experiment_commands_are_not_daily_commands(self):
        result = self.router.execute(InteractiveCommand("improvement"), self.context)
        self.assertNotIn("/improvement [TEXT]", HELP_TEXT)
        self.assertIn("unknown command", result.text)
        for name in ("eval", "optimize", "improvement"):
            self.assertNotIn("/" + name, HELP_TEXT)
            self.assertEqual(self.router.execute(InteractiveCommand(name), self.context).text,
                             f"unknown command: /{name}; use /help\n")


if __name__ == "__main__":
    unittest.main()
