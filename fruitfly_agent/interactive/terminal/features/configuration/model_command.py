"""Save and apply an explicit model choice through the ordinary host transaction."""
from fruitfly_agent.interactive.contracts.commands import CommandPanel, CommandResult, CommandSection
from fruitfly_agent.interactive.terminal.rendering.panels import panel_result
from .menu import TerminalConfigurationFrontend


def model_handler(*, configuration, status, busy, apply_configuration, menu_scope,
                  input_stream, output_stream, line_editor):
    async def handle(command):
        if len(command.arguments) > 1:
            return CommandResult(text='usage: /model [ALIAS]\n')
        if busy():
            return CommandResult(text='Finish active work or press Ctrl+C before switching models.\n')
        controller = configuration()
        if controller is None or apply_configuration is None:
            return CommandResult(text='Model switching is unavailable in this host.\n')
        try:
            snapshot = controller.snapshot()
            if snapshot.changed:
                return CommandResult(text='Configuration has an unsaved draft. Use /config to apply or discard it before /model.\n')
            frontend = TerminalConfigurationFrontend(controller, input_stream=input_stream,
                output_stream=output_stream, line_editor=line_editor())
            alias = command.arguments[0] if command.arguments else None
            if alias is None:
                with menu_scope():
                    alias = frontend.choose_session_model(status().model_profile)
                if alias is None:
                    return CommandResult(text='Model unchanged. Review any staged edits with /config.\n')
            if alias not in snapshot.model_profiles:
                return panel_result(CommandPanel('Unknown model', (
                    CommandSection('models', 'Available aliases', tuple((name, '') for name in snapshot.model_profiles)
                        or (('Models', 'No configured aliases. Use /config to add one.'),)),),
                    'Use /model ALIAS to save and switch.'))
            if alias == status().model_profile and alias == snapshot.model_profile:
                return CommandResult(text=f'Already using {alias}.\n')
            setup = getattr(controller, 'model_setup', None)
            if setup is not None and setup.credential_status(alias) in {'API key missing', 'Authorization required'}:
                with menu_scope():
                    if not frontend.complete_model_credentials(alias):
                        return CommandResult(text='Model unchanged; credential setup was cancelled.\n')
            if busy():
                return CommandResult(text='Active work started; model unchanged. Any credential draft is retained in /config.\n')
            controller.select_model(alias)
            await apply_configuration()
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            return CommandResult(text=f'Model not switched; conversation and draft retained: {exc}\nUse /config to edit or retry.\n')
        return CommandResult(text=f'✓ Model saved and switched to {alias}; conversation retained.\n')
    return handle
