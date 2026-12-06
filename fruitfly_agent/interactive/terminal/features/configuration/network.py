"""Flat Direct/Proxy switches for every host-declared network service."""
from copy import deepcopy

from fruitfly_agent.interactive.terminal.io.input import read_field_line
from fruitfly_agent.interactive.terminal.io.menu import MenuAction, MenuHelp, MenuRow, navigate_menu


def _effective(document, service):
    entries = document.get('routes', {}).get(service.namespace, {})
    default = document.get('default', {'mode': 'direct'})
    base = entries.get(service.keys[0], default)
    if base['mode'] == 'inherit':
        base = default
    values = []
    for key in service.keys:
        route = entries.get(key, base)
        values.append(default if route['mode'] == 'inherit' else route)
    return values


def _status(routes):
    if any(route != routes[0] for route in routes[1:]):
        return '[ ] Direct  [ ] Proxy · Mixed'
    route = routes[0]
    if route['mode'] == 'direct':
        return '[✓] Direct  [ ] Proxy'
    if route['mode'] == 'environment':
        return '[ ] Direct  [✓] Proxy · Terminal environment'
    return '[ ] Direct  [✓] Proxy · ' + route['proxy']


def edit_network(form, read_document, stage, read_rows) -> None:
    document = deepcopy(read_document())
    selected = 1
    notice = ''
    while True:
        services = read_rows()
        proxies = document.get('proxies', {})
        proxy_name = next(iter(proxies), 'local')
        address = proxies.get(proxy_name, {}).get('url', '')
        rows = [MenuRow('Edit proxy…' if address else 'Add proxy…', address or 'Set an HTTP(S) or SOCKS5 URL',
                        help=MenuHelp('Proxy address', 'Used when switching a service to Proxy.'))]
        for service in services:
            rows.append(MenuRow(service.label, _status(_effective(document, service)), section=service.group,
                help=MenuHelp(service.label, 'Space or Enter switches Direct / Proxy for this service.')))
        rows.append(MenuRow('Back'))
        selected = min(selected, len(rows) - 1)
        form.renderer.render(title='Network and proxy',
            subtitle='Direct ignores terminal proxy variables. Proxy uses the address above.',
            rows=tuple(rows), selected=selected, notice=notice,
            instructions='↑↓ move · Space / Enter switch · Esc / q back')
        event = form.menu_input.read_event()
        selected, handled = navigate_menu(event, selected, len(rows))
        if handled:
            continue
        if event.action in (MenuAction.BACK, MenuAction.QUIT):
            return
        if event.action not in (MenuAction.ACTIVATE, MenuAction.TOGGLE):
            continue
        if selected == len(rows) - 1:
            return
        candidate = deepcopy(document)
        if selected == 0:
            value = read_field_line(form.line_editor, 'Proxy URL (blank keeps current address)')
            if value is None or value == '/cancel' or not value.strip():
                continue
            candidate.setdefault('proxies', {}).setdefault(proxy_name, {})['url'] = value.strip()
        else:
            service = services[selected - 1]
            routes = _effective(document, service)
            if all(route['mode'] in ('proxy', 'environment') for route in routes):
                route = {'mode': 'direct'}
            else:
                if not address:
                    notice = 'Set Proxy address before selecting Proxy.'
                    continue
                route = {'mode': 'proxy', 'proxy': proxy_name}
            entries = candidate.setdefault('routes', {}).setdefault(service.namespace, {})
            for key in service.keys:
                entries[key] = dict(route)
        try:
            result = form.apply(stage, candidate)
        except (ValueError, OSError) as exc:
            notice = str(exc)
            continue
        if result is not None:
            document = candidate
            notice = result.message
        else:
            notice = 'Could not stage network settings. Review the proxy address and configuration.'
