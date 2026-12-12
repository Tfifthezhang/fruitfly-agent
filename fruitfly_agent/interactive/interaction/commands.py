"""Parsing and routing for the built-in interactive command vocabulary."""

from __future__ import annotations

from collections.abc import Mapping
import json
from threading import RLock
from dataclasses import replace as replace_description

from fruitfly_agent.interactive.contracts.commands import (
    CommandDescription,
    format_command_help,
    command_help_result,
    InteractiveCommand,
    CommandResult,
    CommandPanel,
    CommandMeter,
    CommandSection,
    CommandContext,
    CommandHandler,
)
from fruitfly_agent.interactive.contracts.models import InteractiveMechanism, InteractiveStatus


def parse_command(text: str) -> InteractiveCommand | None:
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    parts = stripped[1:].split()
    if not parts:
        return InteractiveCommand(name="")
    name = parts[0].lower()
    # Multi-segment absolute paths are ordinary prompt content, not slash
    # commands. Command names are a single path-free token such as ``/help``.
    if "/" in name or "\\" in name:
        return None
    name = _ALIASES.get(name, name)
    raw_arguments = stripped[1 + len(parts[0]):].lstrip()
    return InteractiveCommand(name=name, arguments=tuple(parts[1:]), raw_arguments=raw_arguments)


class CommandRouter:
    """Dispatch local commands without coupling them to terminal I/O."""

    def __init__(
        self,
        handlers: Mapping[str, CommandHandler] | None = None,
    ) -> None:
        self._lock = RLock()
        self._entries: dict[str, tuple[CommandDescription, CommandHandler]] = {description.name: (description, self._show_help if handler is None else handler)
                         for description, handler in _BUILTIN_ENTRIES}
        for name, handler in (handlers or {}).items():
            self.register(name, handler, replace=True)

    def register(self, name: str, handler: CommandHandler, *, replace: bool = False,
                 summary: str = '', usage: str = '', discoverable: bool = True, help_group: str = 'commands') -> None:
        if not callable(handler):
            raise TypeError('command handler must be callable')
        description = CommandDescription(name, summary, usage, discoverable, help_group=help_group)
        with self._lock:
            if name in self._entries and not replace:
                raise ValueError(f'command already registered: {name}')
            prior = self._entries.get(name)
            if prior is not None:
                description = replace_description(description, aliases=prior[0].aliases)
            self._entries[name] = description, handler

    def descriptions(self) -> tuple[CommandDescription, ...]:
        with self._lock:
            return tuple(description for description, _ in self._entries.values())

    @property
    def uses_default_help(self) -> bool:
        with self._lock:
            return self._entries['help'][1] == self._show_help

    def _show_help(self, command: InteractiveCommand, context: CommandContext) -> CommandResult:
        return command_help_result(self.descriptions(), command.arguments)

    def execute(
        self,
        command: InteractiveCommand,
        context: CommandContext,
    ) -> CommandResult:
        with self._lock:
            entry = self._entries.get(command.name)
        handler = entry[1] if entry is not None else None
        if handler is None:
            return CommandResult(
                text=f"unknown command: /{command.name}; use /help\n"
            )
        return handler(command, context)


def _exit(
    command: InteractiveCommand,
    context: CommandContext,
) -> CommandResult:
    return CommandResult(should_exit=True)


def _status(
    command: InteractiveCommand,
    context: CommandContext,
) -> CommandResult:
    if command.arguments:
        return CommandResult(text="usage: /status\n")
    status = context.status
    runtime_rows = [('Model', status.model), ('Session', status.session_path),
                    ('Messages', str(status.message_count)), ('State', status.application_state),
                    ('Queued', str(status.pending_count)), ('Temporary approvals', str(status.permission_grants)),
                    ]
    if status.prompt_label:
        runtime_rows.append(('Base prompt', status.prompt_label + ' · ' + status.prompt_hash[:15]))
    if status.model_connection:
        runtime_rows.extend((('Connection', status.model_connection), ('Account', status.model_account),
            ('Output reserve', str(status.output_reserve) if status.output_reserve is not None else 'unknown'),
            ('Output limit', 'Server enforced' if status.output_limit_enforced else 'Conservative reservation'),
            ('Billing source', str((status.service_usage or {}).get('billing_source', 'unknown')))))
    context_rows = tuple((line.split(': ', 1)[0], line.split(': ', 1)[1])
                         for line in _context_status(status).splitlines())
    sections = (CommandSection('runtime', 'Runtime', tuple(runtime_rows)),
                CommandSection('context', 'Context summary', context_rows),
                *(section for section in _harness_sections(status) if section.category != 'context'))
    panel = CommandPanel('Status · Active session', sections,
        '/context for capacity and pipeline · /model to switch · /config for settings')
    return CommandResult(text=_panel_text(panel), panel=panel)


def _panel_text(panel: CommandPanel) -> str:
    return '\n'.join((panel.title, *(section.title + '\n' + '\n'.join(
        f'  {label}: {value}' for label, value in section.rows) for section in panel.sections), panel.footer)) + '\n'


def _environment_rows(status: InteractiveStatus) -> tuple[tuple[str, str], ...]:
    environment = status.execution_environment
    rows: tuple[tuple[str, str], ...] = (
        ("Local workspace", status.working_directory),
        ("Execution environment", environment.label if environment is not None else "Unavailable"),
    )
    if environment is not None:
        if environment.server:
            rows += (("Server", environment.server),)
        rows += (("Execution directory", environment.working_directory),)
    if status.execution_environment_observation:
        rows += (("Last environment check", status.execution_environment_observation),)
    return rows


def _context_status(status: InteractiveStatus) -> str:
    tokens = None
    source = ""
    if status.estimated_input_tokens is not None and status.estimate_model == status.model:
        tokens = status.estimated_input_tokens
        source = "estimated; last request"
    elif status.last_input_tokens is not None and status.receipt_model == status.model:
        tokens = status.last_input_tokens
        source = "reported; last request"
    percentage = "unknown"
    if tokens is not None and status.context_window and status.context_window > 0:
        ratio = tokens / status.context_window
        width = 20
        filled = max(0, min(width, int(ratio * width)))
        bar = "#" * filled + "-" * (width - filled)
        percentage = f"[{bar}] {100 * ratio:.1f}% ({source})"
    return (
        f"context usage: {percentage}\n"
        f"compactions: {status.compaction_count:,}\n"
    )


def _harness_sections(status: InteractiveStatus) -> tuple[CommandSection, ...]:
    """Preserve host-declared categories, including extension capabilities."""
    grouped: dict[str, list[InteractiveMechanism]] = {}
    for mechanism in status.mechanism_details:
        grouped.setdefault(mechanism.category, []).append(mechanism)
    detailed_ids = {
        mechanism.mechanism_id for mechanism in status.mechanism_details
    }
    uncategorized = [
        mechanism_id
        for mechanism_id in status.mechanisms
        if mechanism_id not in detailed_ids
    ]
    if uncategorized:
        grouped.setdefault("other", []).extend(
            InteractiveMechanism(item, "other", item) for item in uncategorized
        )

    if status.tool_names:
        grouped.setdefault("tools", [])
    if status.improvement_available:
        grouped.setdefault("improvement", [])
    grouped.setdefault("environment", [])
    grouped.setdefault("context", [])
    order = {name: index for index, name in enumerate((
        "context", "environment", "tools", "workflow", "improvement",
    ))}
    sections = []
    for category in sorted(grouped, key=lambda name: (order.get(name, len(order)), name)):
        mechanisms = grouped[category]
        if category == "context":
            phases: dict[str, list[str]] = {}
            for item in mechanisms:
                phase = item.display_section or item.context_phase or "other"
                phases.setdefault(phase, []).append(item.label)
            phase_order = ("augmentation", "externalization", "reduction")
            rows = [(_category_label(phase), " · ".join(phases.get(phase, ())) or "Not enabled")
                    for phase in (*phase_order, *sorted(set(phases) - set(phase_order)))]
        elif category == "environment":
            rows = list(_environment_rows(status))
            rows.extend((item.label, "Enabled") for item in mechanisms)
        elif category == "tools":
            rows = []
            described: set[str] = set()
            for item in mechanisms:
                names = [name for name in item.tool_names if name in status.tool_names and name not in described]
                rows.extend((name, item.label) for name in names)
                described.update(names)
                if not item.tool_names:
                    rows.append((item.label, "Enabled"))
            rows.extend((name, "Enabled") for name in dict.fromkeys(status.tool_names) if name not in described)
        else:
            rows = [(item.label, "Enabled") for item in mechanisms]
        if rows:
            sections.append(CommandSection(category, _category_label(category), tuple(rows)))
    if not sections:
        sections.append(CommandSection("overview", "Overview", (("Mechanisms", "None enabled"),)))
    if status.tool_services:
        rows = []
        for service in status.tool_services:
            rows.extend(((service.name, service.state), ('Transport', service.transport),
                ('Runs on', service.location), ('Working directory', service.working_directory),
                ('Selected remote tools', ', '.join(service.tools))))
        sections.append(CommandSection('tool-services', 'Tool services', tuple(rows)))
    return tuple(sections)


def _context(command: InteractiveCommand, context: CommandContext) -> CommandResult:
    if command.arguments:
        return CommandResult(text="usage: /context\n")
    status = context.status
    value, source, estimated = None, 'unknown; no matching request measurement', False
    if status.estimated_input_tokens is not None and status.estimate_model == status.model:
        value, source, estimated = status.estimated_input_tokens, 'estimated; last request', True
    elif status.last_input_tokens is not None and status.receipt_model == status.model:
        value, source = status.last_input_tokens, 'reported; last request'
    window = status.context_window if status.context_window and status.context_window > 0 else None
    reserve = status.output_reserve if status.output_reserve is not None else status.max_output_tokens
    known = lambda number: 'unknown' if number is None else f'{number:,}'
    remaining = max(0, window - value - reserve) if window is not None and value is not None and reserve is not None else None
    sections = (
        CommandSection('capacity', 'Context window', (
            ('Model', status.model), ('Input', ('~' if estimated else '') + known(value)),
            ('Window', known(window)), ('Output reserve', known(reserve)),
            ('Available after reserve', ('~' if estimated and remaining is not None else '') + known(remaining)),
            ('Measure', source),
            ('Input / window', f'{value / window:.1%}' if value is not None and window else 'unknown'),
            ('Input / input capacity', f'{value / (window - reserve):.1%}'
                if value is not None and window is not None and reserve is not None and window > reserve else 'unknown'))),
        CommandSection('session', 'Session', (('Messages', str(status.message_count)),
            ('Compactions', str(status.compaction_count)), ('State', status.application_state),
            ('Queue', str(status.pending_count)))),
        *(section for section in _harness_sections(status) if section.category == 'context'),
    )
    footer = 'Last-request snapshot; excludes unsent input. /model switch · /config tune · /new fresh session'
    panel = CommandPanel('Context', sections, footer, CommandMeter(value, window, reserve, estimated))
    text = _context_status(status) + '\n'.join(section.title + '\n' + '\n'.join(
        f'  {label}: {value}' for label, value in section.rows) for section in sections) + '\n' + footer + '\n'
    return CommandResult(text=text, panel=panel)


def _category_label(category: str) -> str:
    return category.replace("-", " ").replace("_", " ").title()


def _trace(
    command: InteractiveCommand,
    context: CommandContext,
) -> CommandResult:
    limit = 12
    if command.arguments:
        try:
            limit = max(1, min(100, int(command.arguments[0])))
        except ValueError:
            return CommandResult(text="usage: /trace [N]\n")
    events = context.trace(limit)
    if not events:
        return CommandResult(text="trace: empty\n")
    rows = []
    for event in events:
        data = event.to_dict()
        rows.append(
            f"{data['sequence']:>3} {data['type']} "
            f"run={str(data['run_id'])[:8]}\n"
        )
        if data['type'] == 'run_finished' and data.get('is_error') and data.get('error_details'):
            rows.append('    ' + json.dumps(data['error_details'], ensure_ascii=True, sort_keys=True) + '\n')
    return CommandResult(text="".join(rows))


def _configuration_unavailable(
    command: InteractiveCommand,
    context: CommandContext,
) -> CommandResult:
    return CommandResult(
        text="the /config selection menu is unavailable in this embedded frontend\n"
    )


def _resume_unavailable(
    command: InteractiveCommand,
    context: CommandContext,
) -> CommandResult:
    return CommandResult(
        text="the /resume session picker is unavailable in this embedded frontend\n"
    )


def _permissions(command: InteractiveCommand, context: CommandContext) -> CommandResult:
    if not command.arguments:
        status = context.status
        rows = (('Temporary approvals', str(status.permission_grants)),
                ('Local execution', 'Approved' if status.local_execution_approved else 'Not approved'),
                ('Configured read roots', ', '.join(status.permission_read_roots) or 'None'),
                ('Configured write roots', ', '.join(status.permission_write_roots) or 'None'))
        return CommandResult(text='\n'.join(f'{label}: {value}' for label, value in rows) + '\n',
            panel=CommandPanel('Permissions', (CommandSection('permissions', 'This runtime', rows),),
                '/permissions clear revokes temporary approvals'))
    if command.arguments != ('clear',):
        return CommandResult(text='usage: /permissions [clear]\n')
    clear = getattr(context, 'clear_authorizations', None)
    if clear is None:
        return CommandResult(text='authorization service unavailable\n')
    clear()
    return CommandResult(text='temporary approvals cleared\n')

_BUILTIN_ENTRIES: tuple[tuple[CommandDescription, CommandHandler | None], ...] = (
    (CommandDescription('help', 'show this help'), None),
    (CommandDescription('status', 'show model, workspace, tools and services', help_group='inspect-knowledge'), _status),
    (CommandDescription('context', 'inspect recorded context capacity and active pipeline', help_group='session-model'), _context),
    (CommandDescription('trace', 'show the latest N frontend events (default: 12)', '/trace [N]', help_group='diagnostics'), _trace),
    (CommandDescription('permissions', 'inspect or revoke temporary approvals', '/permissions [clear]', help_group='diagnostics'), _permissions),
    (CommandDescription('exit', 'leave the interactive session'), _exit),
    (CommandDescription('config', 'requires a configuration frontend', '/config', False), _configuration_unavailable),
    (CommandDescription('resume', 'requires a session picker', '/resume [PATH]', False), _resume_unavailable),
)
_ALIASES = {alias: description.name for description, _ in _BUILTIN_ENTRIES for alias in description.aliases}
# Router reference, including frontend placeholders; live help uses effective registrations.
HELP_TEXT = format_command_help(tuple(description for description, _ in _BUILTIN_ENTRIES), include_hidden=True).rstrip()


__all__ = [
    "HELP_TEXT",
    "CommandContext",
    "CommandHandler",
    "CommandResult",
    "CommandRouter",
    "InteractiveCommand",
    "parse_command",
]
