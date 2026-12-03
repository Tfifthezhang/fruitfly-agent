"""Bind built-in command handlers without adding branches to the input loop."""
from fruitfly_agent.interactive.contracts.commands import CommandResult
from fruitfly_agent.interactive.terminal.features.retained_state.commands import retained_handler, skill_creator_handler
from fruitfly_agent.interactive.terminal.features.operations import operations_handler
from fruitfly_agent.interactive.terminal.features.subagent import subagent_handler
from fruitfly_agent.interactive.terminal.features.configuration.command import configuration_handler
from fruitfly_agent.interactive.terminal.features.resume.command import resume_handler, history_handler


def bind_commands(registry, *, bindings, configuration, status, cancel,
                  menu_scope, input_stream, output_stream, line_editor, write,
                  welcome, show_history, browse_history):
    change_directory = bindings.change_directory
    if change_directory is not None:
        async def cd(command):
            if len(command.arguments) > 1:
                return CommandResult(text='usage: /cd [PATH]\n')
            try:
                result = await change_directory(command.arguments[0] if command.arguments else None)
            except (ValueError, OSError, RuntimeError) as exc:
                return CommandResult(text='Directory switch failed: ' + str(exc) + '\n')
            return CommandResult(text=result + '\n')
        registry.register('cd', cd, summary='show or switch the execution directory', usage='/cd [PATH]')
    if bindings.conversation is not None:
        registry.register('history', history_handler(show_history, browse_history),
            summary='show recent saved messages or the preceding page', usage='/history [older|close]')
    if bindings.retained_state is not None:
        for name, kind in (('memory', 'memory'), ('skills', 'skill')):
            registry.register(name, retained_handler(kind=kind, describe=bindings.retained_state,
                read=bindings.retained_document, review=bindings.retained_action,
                run=bindings.retained_run),
                summary='inspect retained documents and review pending updates',
                usage='/' + name + ('' if kind == 'memory'
                    else ' [read ID|prepare ID|commit UPDATE|reject UPDATE]'))
        if bindings.retained_action is not None:
            registry.register('skill-creator', skill_creator_handler(bindings.retained_action),
                summary='create or install a reusable Skill',
                usage='/skill-creator <instruction or URL/path>')
    if bindings.subagents is not None:
        registry.register('subagent', subagent_handler(bindings.subagents),
            summary='inspect subagent executions', usage='/subagent [AGENT_ID [RUN_ID]]')
    if bindings.operations is not None:
        registry.register('operations', operations_handler(bindings.operations),
            summary='inspect or cancel background operations', usage='/operations [HANDLE [OFFSET]|cancel HANDLE]')

    def cancel_command(command):
        if command.arguments:
            return CommandResult(text="usage: /cancel\n")
        return CommandResult(text=(
            "cancellation requested; pending inputs cleared\n" if cancel() else "no active run\n"
        ))

    registry.register("cancel", cancel_command, summary='cooperatively stop the active run')
    if configuration() is not None:
        registry.register("config", configuration_handler(
            configuration=configuration, busy=bindings.busy,
            apply_configuration=bindings.apply_configuration, menu_scope=menu_scope, input_stream=input_stream,
            output_stream=output_stream, line_editor=line_editor, write=write,
        ), summary='open the model and mechanism selection menu')
    if bindings.resume is not None:
        registry.register("resume", resume_handler(
            resume=bindings.resume, discover=bindings.discover, discover_progress=bindings.discover_progress, status=status,
            busy=bindings.busy, menu_scope=menu_scope, input_stream=input_stream,
            output_stream=output_stream, line_editor=line_editor, write=write,
            welcome=welcome, show_history=show_history,
        ), summary='continue saved history using current configuration', usage='/resume [PATH]')
