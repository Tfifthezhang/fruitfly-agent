"""Present retained documents and maintenance status."""

from fruitfly_agent.interactive.contracts.commands import CommandPanel, CommandSection
from fruitfly_agent.interactive.terminal.rendering.panels import panel_result


def skills_result(state):
    entries = []
    for entry in state['entries']:
        entries.append((entry.get('name', entry['id']), entry['description']))
        if entry.get('name', entry['id']) != entry['id']:
            entries.append(('ID', entry['id']))
        origin = entry.get('origin')
        if origin:
            entries.append(('Source', origin['source'] + '@' + origin['revision']))
        elif entry.get('kind') or entry.get('status'):
            entries.append(('State', ' · '.join(filter(None, (entry.get('kind'), entry.get('status'))))))
    pending = tuple((row['id'], row['operation']) for row in state.get('pending', ()))
    sections = [CommandSection('retained', 'Installed', tuple(entries) or (('Skills', 'No retained documents.'),)),
                CommandSection('retained', 'Review', (('Pending updates', str(len(pending))), *pending))]
    diagnostics = tuple(('Source diagnostic', message) for message in state.get('diagnostics', ()))
    if diagnostics:
        sections.append(CommandSection('retained', 'Diagnostics', diagnostics))
    maintenance = tuple((label, state[key]) for key, label in (('error', 'Maintenance'), ('refresh_error', 'Refresh error'))
                        if state.get(key))
    if state.get('refresh_pending'):
        maintenance += (('Refresh', 'Saved content awaits the next checked session refresh.'),)
    if maintenance:
        sections.append(CommandSection('retained', 'Maintenance', maintenance))
    return panel_result(CommandPanel('Skills', tuple(sections), '/skills read ID · /skills create INSTRUCTION'))


def markdown_memory_result(state):
    storage = (('Project Markdown', state['markdown_path']),
               ('Personal Markdown', state['personal_markdown_path']))
    paths = state.get('markdown_files', {})
    entries = tuple((entry['description'], paths.get(entry['id'], entry['id']))
                    for entry in state.get('entries', ()))
    result = state.get('last_result')
    maintenance = state.get('refresh_error') or state.get('error')
    if not maintenance:
        maintenance = ('Saved batch ' + result['timestamp']) if result else 'Waiting for eligible evidence.'
    return panel_result(CommandPanel('Memory', (
        CommandSection('context-manager', 'Storage', storage),
        CommandSection('workflow', 'Maintenance', (('Status', maintenance),)),
        CommandSection('context-manager', 'Retained entries', entries or (('Entries', 'No retained documents.'),)),
    )))


def memory_result(state, *, detailed=False):
    location = state.get('memory_path') or 'Unavailable'
    enabled = state.get('auto_enabled')
    trigger = ('blocked by unresolved batches' if state.get('blocked') else
               'automatic upkeep is queued' if enabled and state.get('automatic_due') else
               'below thresholds' if enabled else 'automatic upkeep is disabled')
    lines = []
    if state.get('error'):
        lines.append('Last upkeep error: ' + state['error'])
    active = state.get('operations', ())
    for row in active:
        lines.append('Paused batch: ' + row['id'] + ' · ' + row['status'] + ' · ' + row['operation'])
        if row['status'] == 'running':
            lines.append('Memory upkeep is running. Use /memory details to inspect counters.')
        elif row.get('recoverable') is False:
            lines.append('This legacy batch has no recovery journal. Use /memory discard ' + row['id'] + ' to end it without deleting evidence, then /memory run.')
        elif 'conditions' in str(state.get('error', '')).lower():
            lines.append('Environment changed. Restore its original conditions, or run /memory discard ' + row['id'] + ' then /memory run to start with current conditions.')
        elif row['status'] in {'retry-authorized', 'retry-generation'}:
            lines.append('Retry is already authorized. Use /memory run ' + row['id'] + ' to resume this batch.')
        else:
            lines.append('To authorize retry: /memory retry ' + row['id'])
    if state.get('can_run_manually'):
        lines.append('Manual upkeep: /memory run')
    if not detailed:
        lines.append('Use /memory details to inspect changed entry IDs.')
    if state.get('refresh_pending'):
        lines.append('Saved memory will load after the next checked session refresh.')
    if state.get('refresh_error'):
        lines.append('Refresh failed; this session uses its previous snapshot. ' + state['refresh_error'])
    maintenance = [('Automatic upkeep', 'enabled' if enabled else 'disabled'), ('Trigger', trigger)]
    maintenance.extend(('Status', line) for line in lines)
    if 'user_chars' in state:
        maintenance.extend((('Unprocessed user characters', str(state['user_chars'])),
                            ('New completed turns', str(state['user_turns']))))
    if result := state.get('last_result'):
        for key, label in (('added', 'Added'), ('updated', 'Updated'), ('removed', 'Removed')):
            identities = result[key]
            value = str(len(identities))
            if detailed and identities:
                value += ' · ' + ', '.join(identities)
            maintenance.append((label, value))
        maintenance.append(('Saved batch', result['id']))
        if detailed and result.get('evidence'):
            maintenance.append(('Evidence message IDs', ', '.join(result['evidence'])))
    maintenance.extend(('Pending update', row['id'] + ' · ' + row['operation'])
                       for row in state.get('pending', ()))
    revisions = tuple((label, state.get(key) or 'Unavailable') for label, key in
                      (('Saved revision', 'saved_revision'), ('Loaded revision', 'loaded_revision')))
    entries = tuple((entry['id'], entry['description'] + (' · ' + entry['scope'] if entry.get('scope') else ''))
                    for entry in state.get('entries', ()))
    return panel_result(CommandPanel('Memory', (
        CommandSection('context-manager', 'Storage', (('Memory location', location), *revisions)),
        CommandSection('workflow', 'Maintenance', tuple(maintenance)),
        CommandSection('context-manager', 'Retained entries', entries or (('Entries', 'No retained documents.'),)),
    )))


def render_state(state, *, kind='skill', detailed=False):
    if kind == 'memory':
        return memory_result(state, detailed=detailed).text
    lines = []
    for entry in state['entries']:
        source = entry.get('origin')
        details = (' · ' + source['source'] + '@' + source['revision']) if source else (
            ' · ' + entry.get('kind', '') + ' · ' + entry.get('status', ''))
        lines.extend((entry.get('name', entry['id']), '  ' + ' '.join(entry['description'].split()),
            '  ' + details.removeprefix(' · '), ''))
    lines.extend('Source diagnostic: ' + message for message in state.get('diagnostics', ()))
    if not lines:
        lines.append('No retained documents.')
    if 'user_chars' in state:
        lines.append(f"Unprocessed user characters: {state['user_chars']}; new completed turns: {state['user_turns']}")
    lines.extend('Pending update: ' + row['id'] + ' · ' + row['operation'] for row in state['pending'])
    for row in state.get('operations', ()):
        action = ('/memory run ' + row['id'] if row['status'] in {'retry-authorized', 'retry-generation'}
            else '/memory retry ' + row['id'])
        lines.append('Maintenance operation (' + row['status'] + '): ' + row['id'] + ' · ' + row['operation'] +
            '; use ' + action + '.')
    if state.get('error'):
        lines.append('Maintenance: ' + state['error'])
    if state.get('refresh_pending'):
        lines.append('Saved memory awaits the next checked session refresh.')
    if state.get('refresh_error'):
        lines.append('Memory refresh failed; this task uses the previous snapshot. ' + state['refresh_error'])
    return '\n'.join(lines) + '\n'
