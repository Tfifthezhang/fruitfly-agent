"""Read-only compact status; estimates retain their last-request scope."""
from __future__ import annotations
from fruitfly_agent.interactive.contracts.models import InteractiveStatus
from fruitfly_agent.interactive.terminal.io.text import safe_terminal_text, truncate_cells, cell_width
from fruitfly_agent.interactive.terminal.io.theme import Theme, progress_bar


def render_status_bar(status: InteractiveStatus, *, columns: int, color: bool,
                      hint: str = '', theme: Theme | None = None) -> tuple[str, str]:
    theme = theme if color and theme is not None else Theme('ansi16' if color else 'none')
    tokens = None
    source = ''
    if status.estimated_input_tokens is not None and status.estimate_model == status.model:
        tokens, source = status.estimated_input_tokens, '~'
    elif status.last_input_tokens is not None and status.receipt_model == status.model:
        tokens, source = status.last_input_tokens, ''
    context = 'Ctx —'
    if tokens is not None and status.context_window and status.context_window > 0:
        ratio = tokens / status.context_window
        tone = 'error' if ratio > .9 else 'warning' if ratio >= .7 else 'muted'
        text = f'{source}{ratio:.0%} last req'
        if columns >= 60:
            text += ' ' + progress_bar(ratio)
        elif columns < 24:
            text = f'{source}{ratio:.0%}'
        context = theme.paint(text, tone)
    width = max(1, columns - 1)
    model = truncate_cells(safe_terminal_text(status.model), max(4, width // 3))
    left = model + ' · ' + context
    if status.pending_count:
        left += f' · Q:{status.pending_count}'
    if status.compaction_count:
        left += f' · ↻{status.compaction_count}'
    environment = status.execution_environment
    right = ''
    environment_tone = 'muted'
    if environment:
        right = safe_terminal_text(environment.label + (' ' + environment.server if environment.server else ''))
        observation = status.execution_environment_observation.partition(' · ')[0]
        if observation:
            right += ' · ' + safe_terminal_text(observation)
            environment_tone = 'success' if observation == 'Verified' else 'warning'
    if hint:
        right += (' · ' if right else '') + hint
    return truncate_cells(left, width), theme.paint(truncate_cells(right, max(0, width - cell_width(left) - 2)), environment_tone)
