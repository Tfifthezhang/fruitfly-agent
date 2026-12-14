"""Bind built-in command handlers without adding branches to the input loop."""
from fruitfly_agent.interactive.contracts.commands import CommandResult
from fruitfly_agent.interactive.terminal.features.retained_state.commands import retained_handler
from fruitfly_agent.interactive.terminal.features.tasks import tasks_handler
from fruitfly_agent.interactive.terminal.features.new_session import new_session_handler
from fruitfly_agent.interactive.terminal.features.configuration.model_command import model_handler
from fruitfly_agent.interactive.terminal.features.configuration.command import configuration_handler
from fruitfly_agent.interactive.terminal.features.resume.command import resume_handler, history_handler


def bind_commands(registry, *, bindings, configuration, status, cancel,
                  menu_scope, input_stream, output_stream, line_editor, write,
                  welcome, show_history, browse_history):
    change_directory = bindings.change_directory
    if change_directory is not None:
        async def cd(command):
            path = _path_argument(command)
            try:
                result = await change_directory(path or None)
            except (ValueError, OSError, RuntimeError) as exc:
                return CommandResult(text='Directory switch failed: ' + str(exc) + '\n')
            return CommandResult(text=result + '\n')
        registry.register('cd', cd, summary='show or switch the execution directory', usage='/cd [PATH]', help_group='session-model')
    if bindings.conversation is not None:
        registry.register('history', history_handler(show_history, browse_history),
            summary='show recent saved messages or the preceding page', usage='/history [older|close]', help_group='diagnostics')
    if bindings.retained_state is not None:
        for name, kind in (('memory', 'memory'), ('skills', 'skill')):
            registry.register(name, retained_handler(kind=kind, describe=bindings.retained_state,
                read=bindings.retained_document, review=bindings.retained_action,
                run=bindings.retained_run),
                summary='inspect retained documents and review pending updates',
                usage='/' + name + ('' if kind == 'memory'
                    else ' [create INSTRUCTION|read ID|prepare ID|commit UPDATE|reject UPDATE]'), help_group='inspect-knowledge')
    if bindings.attach_resource is not None:
        def resource(command):
            attach = bindings.attach_resource()
            if attach is None:
                return CommandResult(text='Resource attachments unavailable.\n')
            if not command.arguments:
                return CommandResult(text='usage: /resource PATH\n')
            try:
                reference = attach(_path_argument(command))
            except (OSError, ValueError) as exc:
                from fruitfly_agent.interactive.terminal.io.text import safe_terminal_text
                return CommandResult(text=safe_terminal_text(str(exc)) + '\n')
            return CommandResult(submit_prompt='User-supplied resource for the current task: ' + reference)
        registry.register('resource', resource, summary='retain and share one local file with this session',
                          usage='/resource PATH', help_group='session-model')
    if bindings.task_progress is not None:
        from fruitfly_agent.interactive.terminal.features.plan import plan_handler
        registry.register('plan', plan_handler(bindings.task_progress, bindings.busy, cancel),
            summary='inspect or control work on the current objective',
            usage='/plan [ID|history|checks|blockers|pause|continue|cancel ID|reopen ID|accept ID]', help_group='inspect-knowledge')
    if bindings.subagents is not None or bindings.operations is not None:
        registry.register('tasks', tasks_handler(bindings.subagents, bindings.operations),
            summary='inspect subagents and background operations',
            usage='/tasks [agent AGENT_ID [RUN_ID]|operation HANDLE [OFFSET]|cancel HANDLE]', help_group='inspect-knowledge')
    if bindings.rebuild is not None:
        registry.register('new', new_session_handler(rebuild=bindings.rebuild, configuration=configuration,
            busy=bindings.busy, status=status, welcome=welcome), summary='start a fresh session using saved configuration',
            help_group='session-model')

    def cancel_command(command):
        if command.arguments:
            return CommandResult(text="usage: /cancel\n")
        return CommandResult(text=(
            "cancellation requested; pending inputs cleared\n" if cancel() else "no active run\n"
        ))

    registry.register("cancel", cancel_command, summary='cooperatively stop the active run', help_group='diagnostics')
    if configuration() is not None:
        registry.register('model', model_handler(configuration=configuration, status=status, busy=bindings.busy,
            apply_configuration=bindings.apply_configuration, menu_scope=menu_scope, input_stream=input_stream,
            output_stream=output_stream, line_editor=line_editor), summary='save and switch the active model',
            usage='/model [ALIAS]', help_group='session-model')
        registry.register("config", configuration_handler(
            configuration=configuration, busy=bindings.busy,
            apply_configuration=bindings.apply_configuration, menu_scope=menu_scope, input_stream=input_stream,
            output_stream=output_stream, line_editor=line_editor, write=write,
        ), summary='open the model and mechanism selection menu', help_group='session-model')
    if bindings.resume is not None:
        registry.register("resume", resume_handler(
            resume=bindings.resume, discover=bindings.discover, discover_progress=bindings.discover_progress, status=status,
            busy=bindings.busy, menu_scope=menu_scope, input_stream=input_stream,
            output_stream=output_stream, line_editor=line_editor, write=write,
            welcome=welcome, show_history=show_history,
        ), summary='continue saved history using current configuration', usage='/resume [PATH]', help_group='session-model')


def _path_argument(command):
    path = command.raw_arguments or ' '.join(command.arguments)
    if len(path) >= 2 and path[0] in ('"', "'") and path[-1] == path[0]:
        path = path[1:-1]
    else:
        path = path.replace(r'\ ', ' ')
    return path
