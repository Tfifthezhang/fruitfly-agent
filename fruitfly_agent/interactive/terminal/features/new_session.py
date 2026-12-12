"""Open a fresh Session only after checking idle state and configuration drafts."""
from fruitfly_agent.interactive.contracts.commands import CommandResult


def new_session_handler(*, rebuild, configuration, busy, status, welcome):
    async def handle(command):
        if command.arguments:
            return CommandResult(text='usage: /new\n')
        if busy():
            return CommandResult(text='Finish active work or press Ctrl+C before starting a new session.\n')
        try:
            controller = configuration()
            if controller is not None and controller.snapshot().changed:
                return CommandResult(text='Configuration has an unsaved draft. Use /config to apply or discard it before /new.\n')
            await rebuild()
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            return CommandResult(text=f'Could not start a new session; previous conversation retained: {exc}\n')
        welcome(status())
        return CommandResult(text='New session started using saved configuration. Previous history remains available through /resume.\n')
    return handle
