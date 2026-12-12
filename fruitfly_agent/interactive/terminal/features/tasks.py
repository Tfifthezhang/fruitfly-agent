"""Present independent child and background-operation capabilities in one task view."""
from collections import Counter
from dataclasses import replace
from typing import Callable
from fruitfly_agent.interactive.contracts.commands import CommandPanel, CommandResult, CommandSection, InteractiveCommand
from fruitfly_agent.interactive.contracts.subagents import SubagentMonitor
from fruitfly_agent.interactive.terminal.io.text import safe_terminal_text
from fruitfly_agent.interactive.terminal.rendering.formatting import format_duration
from fruitfly_agent.interactive.terminal.rendering.panels import panel_result


def tasks_handler(subagents=None, operations=None):
    agent = _agent_handler(subagents or (lambda: None))
    operation = _operation_handler(operations or (lambda: None))
    async def execute(command):
        args = command.arguments
        if args:
            route, tail = args[0], args[1:]
            if route == 'agent' and len(tail) in {1, 2}:
                return agent(InteractiveCommand('tasks', tail))
            if route == 'operation' and len(tail) in {1, 2}:
                return await operation(InteractiveCommand('tasks', tail))
            if route == 'cancel' and len(tail) == 1:
                return await _cancel_operation(operations, tail[0])
            return CommandResult(text='usage: /tasks [agent AGENT_ID [RUN_ID]|operation HANDLE [OFFSET]|cancel HANDLE]\n')
        results = (('Subagents', agent(InteractiveCommand('tasks'))),
                   ('Background operations', await operation(InteractiveCommand('tasks'))))
        sections = []
        for label, result in results:
            if result.panel is None:
                sections.append(CommandSection('tasks', label, (('Status', result.text.strip()),)))
            else:
                sections.extend(replace(section, title=label + ' · ' + section.title) for section in result.panel.sections)
                if result.panel.footer:
                    sections.append(CommandSection('tasks', label + ' · Navigation', (('Details', result.panel.footer),)))
        return panel_result(CommandPanel('Tasks', tuple(sections),
            'Snapshot only. /tasks agent AGENT_ID [RUN_ID] · /tasks operation HANDLE [OFFSET] · /tasks cancel HANDLE'))
    return execute


def _agent_handler(query: Callable[[], SubagentMonitor | None]) -> Callable[[InteractiveCommand], CommandResult]:
    def execute(command: InteractiveCommand) -> CommandResult:
        service = query()
        if service is None:
            return CommandResult(text='Subagent is disabled.\n')
        args = command.arguments
        if len(args) > 2:
            return CommandResult(text='usage: /tasks agent [AGENT_ID [RUN_ID]]\n')
        if args:
            try:
                value = service.detail(args[0], args[1] if len(args) == 2 else None)
            except ValueError:
                return CommandResult(text='Unknown subagent execution.\n')
            def known(number: object) -> str:
                return 'unknown' if number is None else str(number)
            result_rows = [('Reference', value.result_reference or 'unavailable')]
            if value.error:
                result_rows.append(('Error', value.error))
            if value.summary:
                result_rows.append(('Summary', value.summary))
            if not value.error and not value.summary:
                result_rows.append(('Result', 'No result yet.'))
            return panel_result(CommandPanel('Subagent execution', (
                CommandSection('tools', 'Task', (
                    ('Task', value.task), ('Agent ID', value.agent_id), ('Run ID', value.run_id),
                    ('Model profile', value.model_profile or 'unknown'), ('Model', value.model or 'unknown'))),
                CommandSection('workflow', 'Status', (
                    ('State', value.state), ('Activity', value.activity), ('Cleanup', value.cleanup),
                    ('Recorded elapsed', 'unknown' if value.elapsed_seconds is None else format_duration(value.elapsed_seconds)))),
                CommandSection('environment', 'Recorded usage', (
                    ('Main model requests', str(value.model_requests)), ('Tool calls', str(value.tool_calls)),
                    ('Input tokens', known(value.input_tokens)), ('Output tokens', known(value.output_tokens)))),
                CommandSection('improvement', 'Result', tuple(result_rows)),
            ), 'Usage may be incomplete while execution is unfinished.'))
        snapshot = service.snapshot()
        executions = snapshot.executions
        rows = executions[-50:]
        counts = Counter(value.state for value in executions)
        sections = [
            CommandSection('environment', 'Counts', (
                ('Agents', str(len({value.agent_id for value in executions}))),
                ('Executions', str(len(executions))), ('Shown', str(len(rows))),
                ('Concurrency limit', str(snapshot.max_concurrent)), ('Revision', str(snapshot.revision)))),
            CommandSection('workflow', 'Statuses · all retained executions',
                tuple((state, str(count)) for state, count in counts.items()) or (('States', 'none'),)),
        ]
        if snapshot.poisoned:
            sections.append(CommandSection('improvement', 'Resource warning', (
                ('Admission', 'Resource retirement is unconfirmed; further execution is blocked.'),)))
        for index, value in enumerate(rows, 1):
            task = value.task[:160] + ('…' if len(value.task) > 160 else '')
            sections.append(CommandSection('tools', f'Task {index} · {value.state}', (
                ('Task', task), ('Agent ID', value.agent_id), ('Run ID', value.run_id),
                ('State', value.state), ('Activity', value.activity))))
        footer = '/tasks agent AGENT_ID [RUN_ID] for details.'
        if not executions:
            footer = 'No subagents. ' + footer
        if len(executions) > 50:
            footer = 'Counts cover all retained executions; showing the latest 50. Use exact IDs for earlier details. ' + footer
        return panel_result(CommandPanel('Subagents', tuple(sections), footer))
    return execute


async def _cancel_operation(query, handle):
    service = query() if query else None
    if service is None:
        return CommandResult(text='Background operations are unavailable.\n')
    try:
        value = await service.cancel(handle)
    except ValueError as exc:
        return CommandResult(text=f'Could not cancel background operation: {exc}\n')
    return CommandResult(text=f'{value.handle}: {value.state}\n')


def _operation_handler(query):
    async def execute(command):
        service = query()
        if service is None:
            return CommandResult(text='Background operations are unavailable.\n')
        arguments = command.arguments
        if arguments:
            if len(arguments) > 2:
                return CommandResult(text='usage: /tasks operation HANDLE [OFFSET]\n')
            try:
                offset = int(arguments[1]) if len(arguments) == 2 else 0
                if offset < 0:
                    raise ValueError('offset must be nonnegative')
                text = service.output(arguments[0], offset=offset)
            except ValueError as exc:
                return CommandResult(text=f'Could not read background operation: {exc}\n')
            return CommandResult(text=safe_terminal_text(text) + '\n')
        values = service.statuses()
        counts = Counter(value.state for value in values)
        sections = [
            CommandSection('environment', 'Counts', (('Operations', str(len(values))),)),
            CommandSection('workflow', 'Statuses',
                tuple((state, str(count)) for state, count in counts.items()) or (('States', 'none'),)),
        ]
        for index, value in enumerate(values, 1):
            rows = [('Task', value.description or 'No description supplied.'),
                    ('Handle', value.handle), ('State', value.state),
                    ('Elapsed', format_duration(value.elapsed_seconds))]
            rows.extend((f'Output {number}', line) for number, line in
                        enumerate(value.recent_output.splitlines()[-3:], 1))
            sections.append(CommandSection('tools', f'Task {index} · {value.state}', tuple(rows)))
        footer = '/tasks operation HANDLE [OFFSET] for retained output.'
        if not values:
            footer = 'No background operations. ' + footer
        return panel_result(CommandPanel('Background operations', tuple(sections), footer))
    return execute
