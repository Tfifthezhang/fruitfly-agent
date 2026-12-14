"""Pure responsive welcome cards; capabilities are supplied by the caller."""
from __future__ import annotations
from itertools import zip_longest
from fruitfly_agent.interactive.contracts.models import InteractiveStatus
from fruitfly_agent.interactive.terminal.io.theme import Theme
from fruitfly_agent.interactive.terminal.io.text import cell_width, pad_cells, truncate_cells, wrap_cells, safe_terminal_text
from .branding import FRUIT_FLY_PARTS, FRUIT_FLY_MINI_EMBLEM, FRUIT_FLY_TINY_EMBLEM

_PART_COLORS = {
    'eye': ('f06b64', 'd4463f', (203, 160), 91),
    'wing': ('8fb9c5', '467c8c', (109, 66), 36),
    'body': ('cc9046', '9a5f1a', (179, 130), 33),
    'gold': ('ecb45e', 'b87a24', (215, 136), 93),
    'limb': ('a8bdc9', '5f7280', (146, 66), 2),
}


def render_mini_header(*, columns: int, color: bool = False, theme: Theme | None = None) -> tuple[str, ...]:
    theme = theme if color and theme is not None else Theme('ansi16' if color else 'none')
    width = max(1, columns - 1)
    return tuple(truncate_cells(_mini_line(line, theme), width) for line in FRUIT_FLY_MINI_EMBLEM)


def _mini_line(line: str, theme: Theme) -> str:
    return ''.join(theme.paint_rgb(char, *_PART_COLORS['eye']) if char == '◉'
                   else theme.paint(char, 'brand') for char in line)


def render_welcome(status: InteractiveStatus, *, columns: int, terminal_ui: bool,
                   color: bool, theme: Theme | None = None) -> str:
    if not terminal_ui:
        return '\n'.join([f'FruitFlyAgent interactive · {status.model}', *_environment_lines(status),
            'Type a task, or /config for settings and /help for commands.']) + '\n'
    theme = theme if color and theme is not None else Theme('ansi16' if color else 'none')
    width = max(4, min(columns - 1, 108))
    model = safe_terminal_text(status.model)
    runtime = [('Model', model)]
    if status.prompt_label:
        runtime.append(('Prompt', safe_terminal_text(status.prompt_label)))
    environment = status.execution_environment
    runtime.extend([('Workspace', safe_terminal_text(status.working_directory)),
                    ('Execution', safe_terminal_text(environment.label) if environment else 'Unavailable')])
    if environment:
        if environment.server:
            runtime.append(('Server', safe_terminal_text(environment.server)))
        runtime.append(('Directory', safe_terminal_text(environment.working_directory)))
    if status.model_connection:
        runtime.append(('Plan', safe_terminal_text(status.model_connection + ' · ' + status.model_account)))
    runtime.append(('Session', ('resumed' if status.message_count else 'new') + f' · {status.message_count} messages'))
    hints = (('/model', 'switch model'), ('/context', 'context capacity'), ('/config', 'settings'),
             ('/resume', 'history'), ('/help', 'commands'))

    def runtime_lines(budget: int) -> list[str]:
        result = [theme.paint(part, 'brand_alt', bold=True) for part in wrap_cells('Runtime', budget)]
        for label, value in runtime:
            prefix = f'{label:<10}' if budget >= 28 else label + ': '
            wrapped = wrap_cells(prefix + value, budget)
            result.extend(theme.paint(line[:len(prefix)], 'muted') + line[len(prefix):] if index == 0 else line
                          for index, line in enumerate(wrapped))
        return result

    def command_lines(budget: int) -> list[str]:
        result = [theme.paint(part, 'brand_alt', bold=True) for part in wrap_cells('Quick commands', budget)]
        for command, detail in hints:
            wrapped = wrap_cells(f'{command:<10}{detail}', budget)
            result.extend(theme.paint(line[:len(command)], 'brand') + theme.paint(line[len(command):], 'muted')
                          if index == 0 else theme.paint(line, 'muted') for index, line in enumerate(wrapped))
        return result

    def centered(line: str, budget: int) -> str:
        return ' ' * max(0, (budget - cell_width(line)) // 2) + line

    art = [''.join(theme.paint_rgb(text, *_PART_COLORS[part]) for part, text in row) for row in FRUIT_FLY_PARTS]
    wordmark = theme.paint('F R U I T F L Y', 'brand', bold=True)
    if columns >= 80:
        left_width = 30
        right_width = width - left_width - 3
        left = ['', *art, '', wordmark,
                theme.paint('The model organism for', 'muted'), theme.paint('agent research.', 'muted')]
        right = [*runtime_lines(right_width - 2), '', *command_lines(right_width - 2)]
        rows = max(len(left), len(right))
        left = [''] * max(0, (rows - len(left)) // 2) + left
        title = '─ FruitFlyAgent v0.1 '
        top = '╭' + title + '─' * (left_width - cell_width(title)) + '┬' + '─' * right_width + '╮'
        bottom = '╰' + '─' * left_width + '┴' + '─' * right_width + '╯'
        lines = [theme.paint(top, 'subtle')]
        for index in range(rows):
            first = left[index] if index < len(left) else ''
            first = centered(first, left_width)
            second = ' ' + (right[index] if index < len(right) else '')
            lines.append(theme.paint('│', 'subtle') + pad_cells(first, left_width) + theme.paint('│', 'subtle')
                         + pad_cells(second, right_width) + theme.paint('│', 'subtle'))
        lines.append(theme.paint(bottom, 'subtle'))
    elif columns >= 56:
        inner = width - 4
        left_width = inner // 2
        commands = command_lines(inner - left_width)
        header = [pad_cells(centered(mark, left_width), left_width) + hint
                  for mark, hint in zip_longest([*art, wordmark], ['', *commands], fillvalue='')]
        lines = theme.box_card('FruitFlyAgent v0.1', (('', [*header, '', *runtime_lines(inner)]),), width=width)
    else:
        if width >= max(map(cell_width, art)):
            lines = [*(centered(line, width) for line in art), centered('✦ FruitFlyAgent v0.1', width), '']
        else:
            mark = FRUIT_FLY_MINI_EMBLEM if width >= 7 else FRUIT_FLY_TINY_EMBLEM
            lines = [*(_mini_line(line, theme) for line in mark), *wrap_cells('✦ FruitFlyAgent v0.1', width)]
        lines.extend([*runtime_lines(width), '', *command_lines(width)])
    return '\n'.join(lines) + '\n'


def _environment_lines(status: InteractiveStatus, width: int | None = None) -> list[str]:
    environment = status.execution_environment
    rows = [("workspace", status.working_directory),
            ("execution", environment.label if environment is not None else "Unavailable")]
    if environment is not None:
        if environment.server:
            rows.append(("server", environment.server))
        rows.append(("exec cwd", environment.working_directory))
    if status.model_connection:
        rows.append(('plan', status.model_connection + ' · ' + status.model_account))
    lines = [f"  {label}: {safe_terminal_text(value)}" for label, value in rows]
    return lines if width is None else [part for line in lines for part in wrap_cells(line, width)]


