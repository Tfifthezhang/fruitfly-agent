"""Explicit startup review using the existing frontend's terminal ownership."""
import asyncio
import json
import sys
import threading
from fruitfly_agent.interactive.contracts.tool_services import ToolServiceStartPlan
from fruitfly_agent.interactive.terminal.io.text import safe_terminal_text, content_columns, wrap_cells
from fruitfly_agent.interactive.terminal.io.theme import detect_theme
from fruitfly_agent.interactive.terminal.io.input import PollingLineEditor


async def approve_start(plan: ToolServiceStartPlan) -> bool:
    if not sys.stdin.isatty():
        return False
    theme = detect_theme(sys.stdout)
    width = max(8, min(content_columns(sys.stdout), 100))
    fields = [('Service', plan.name), ('Runs on', plan.location), ('Command', plan.command)]
    fields.extend((f'Arg {index}', json.dumps(value, ensure_ascii=False)) for index, value in enumerate(plan.arguments, 1))
    fields.extend([('Directory', plan.working_directory), ('Env vars', ', '.join(plan.environment_names) or 'None')])
    body = [part for label, value in fields for part in wrap_cells(label + ': ' + safe_terminal_text(value), width - 4)]
    body.extend(wrap_cells('This starts a process with current user permissions. Environment values are hidden.', width - 4))
    review = theme.box_card('External Tool Service Startup Review', (('', body),), width=width)
    sys.stdout.write('\n' + '\n'.join(review) + '\nAllow? [y/N] ')
    sys.stdout.flush()
    interrupted = threading.Event()
    editor = PollingLineEditor(sys.stdin, sys.stdout, interrupted)
    reader = asyncio.create_task(asyncio.to_thread(editor.read_line))
    try:
        answer = await asyncio.shield(reader)
        return answer is not None and answer.strip().lower() in {'y', 'yes'}
    finally:
        interrupted.set()
        if not reader.done():
            await asyncio.gather(reader, return_exceptions=True)
