"""Present authorization facts without interpreting or granting permissions."""
from fruitfly_agent.interactive.contracts.events import AuthorizationRequested
from fruitfly_agent.interactive.terminal.io.text import safe_terminal_text


def format_authorization_choice_box(event: AuthorizationRequested) -> tuple[str, tuple[str, ...], str]:
    title = 'Permission · ' + event.tool_name + ' / ' + event.operation
    header = tuple('Target: ' + target for target in event.targets) + (event.summary,)
    if event.operation == 'execute':
        header += ('Local code runs with current user permissions; file/network isolation is unavailable.',)
    return safe_terminal_text(title), tuple(safe_terminal_text(line) for line in header), 'PgUp/PgDn review · ↑↓ choose · Enter confirm · Esc deny'
