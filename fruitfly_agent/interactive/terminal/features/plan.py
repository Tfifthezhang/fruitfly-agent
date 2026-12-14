"""Display snapshots without reading runtime storage."""
import json
from fruitfly_agent.interactive.contracts.commands import CommandResult
from fruitfly_agent.interactive.terminal.io.text import safe_terminal_text


def progress_line(view):
    items = view['items']
    done = sum(i['status'] == 'completed' for i in items)
    focus = next((i for i in items if i['id'] == view['event']['item_id']), None)
    detail = ' · ' + view['objective'][:120]
    if focus:
        detail = ' · ' + focus['id'] + ' ' + focus['status'] + ' ' + (focus['note'] or focus['description'])
    return safe_terminal_text(f"Plan r{view['revision']} · {done}/{len(items)} · {view['status']}" + detail) + '\n'


def plan_handler(query, busy, cancel):
    def execute(command):
        try:
            service = query()
            view = service.snapshot() if service else {}
            if not view.get('revision'):
                return CommandResult(text='No current plan.\n' if service else 'Task management is disabled.\n')
            args = command.arguments
            mode = args[0] if args else ''
            if mode in ('pause', 'continue', 'cancel', 'reopen', 'accept') and len(args) == (
                    2 if mode in ('cancel', 'reopen', 'accept') else 1):
                if busy() and mode != 'pause':
                    return CommandResult(text='Wait for the run to stop first.\n')
                updated = service.control(mode, args[1] if len(args) == 2 else '', view['revision'])
                if mode == 'pause':
                    cancel()
                return CommandResult(text=progress_line(updated), submit_prompt=(
                    'Continue the current plan after reviewing existing effects.' if mode == 'continue' else None))
            if mode.isdecimal() and len(mode) <= 3 and 1 <= int(mode) <= len(view['items']):
                mode = view['items'][int(mode) - 1]['id']
            if len(args) > 1 or mode not in ('', 'history', 'checks', 'blockers') and not any(
                    i['id'] == mode for i in view['items']):
                return CommandResult(text='See /help for /plan usage.\n')
            rows = [view['objective'], *view['requirements'], *view['constraints']]
            if view['pending_sources'] or view['unknown']:
                rows.append('Review ' + ', '.join(view['pending_sources'] + view['unknown']))
            if mode == 'checks' and view.get('last_report'):
                rows.append('Last report ' + json.dumps(view['last_report'], ensure_ascii=False))
            if mode == 'history':
                rows.extend(f"r{e['revision']} {e['kind']} {e['item_id']}" for e in service.history())
            else:
                for index, i in enumerate(view['items'], 1):
                    if mode == 'checks':
                        rows.append(i['id'] + ' acceptance=' + i.get('acceptance', 'not_requested')
                                    + ' ' + json.dumps(i.get('check', 'unchecked'), ensure_ascii=False))
                    elif mode == i['id']:
                        rows.append(json.dumps(i, ensure_ascii=False, indent=2))
                    elif not mode or (mode == 'blockers' and i['status'] in (
                            'blocked', 'failed', 'interrupted', 'waiting_for_user', 'needs_revision')):
                        rows.append(f"{index}. {i['id']} [{i['status']}] {i['description']} {i['note']}")
            return CommandResult(text=progress_line(view) + '\n'.join(map(safe_terminal_text, rows)) + '\n')
        except (ValueError, RuntimeError, OSError) as exc:
            return CommandResult(text='Plan unavailable. ' + safe_terminal_text(str(exc)) + '\n')
    return execute
