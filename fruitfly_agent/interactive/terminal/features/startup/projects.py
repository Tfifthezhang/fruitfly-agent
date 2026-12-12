"""Offline project selection and display-name editing."""
from fruitfly_agent.interactive.terminal.io.input import read_field_line
from fruitfly_agent.interactive.terminal.io.menu import MenuAction, MenuRow, navigate_menu


def choose(panel, service):
    selected = 0
    notice = ""
    while True:
        entries = service.entries()
        rows = tuple(MenuRow(item.name, (item.directory or "Directory unknown") + (' · ' + item.problem if item.problem else ''),
                     value=item.kind.upper(), state='unavailable' if item.problem else '')
                     for item in entries) + (MenuRow("Enter working directory"), MenuRow("Back"))
        panel.renderer.render(title="Projects", subtitle="", rows=rows, selected=selected, notice=notice)
        event = panel.menu_input.read_event()
        selected, handled = navigate_menu(event, selected, len(rows))
        if handled:
            continue
        if event.action in {MenuAction.BACK, MenuAction.QUIT}:
            return None
        if event.action != MenuAction.ACTIVATE:
            continue
        if selected == len(entries) + 1:
            return None
        if selected == len(entries):
            return panel.read_directory()
        entry = entries[selected]
        actions = (MenuRow("Select project"), MenuRow("Rename"),
                   MenuRow("Restore default name"), MenuRow("Back"))
        index = 0
        while True:
            panel.renderer.render(title=entry.name, subtitle=entry.directory or "Directory unknown",
                                  rows=actions, selected=index, notice=entry.problem)
            event = panel.menu_input.read_event()
            index, handled = navigate_menu(event, index, len(actions))
            if handled:
                continue
            if event.action in {MenuAction.BACK, MenuAction.QUIT}:
                break
            if event.action != MenuAction.ACTIVATE:
                continue
            if index == 0:
                return entry
            if index == 3:
                break
            try:
                name = read_field_line(panel.editor, "Project name") if index == 1 else ""
                if name is not None:
                    service.rename(entry.identity, name, entry.revision)
                notice = "Project name saved"
            except (OSError, ValueError) as exc:
                notice = str(exc)
            break
