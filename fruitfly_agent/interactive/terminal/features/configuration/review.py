"""Review configuration choices and collect a decision without saving."""
from fruitfly_agent.interactive.contracts.configuration import ConfigurationSnapshot
from fruitfly_agent.interactive.contracts.configuration_flow import EditDecision
from fruitfly_agent.interactive.terminal.io.menu import MenuAction, MenuHelp, MenuRow, navigate_menu
from .presentation import category_label, category_summary, group_mechanisms, warnings


def confirm_application(render, read_event, details, *, startup, return_to_panel) -> EditDecision:
    selected = 0
    rows: tuple[MenuRow, ...] = (
        MenuRow("Save and return" if return_to_panel else "Save and start" if startup else "Save and apply to this conversation"),
        MenuRow("Continue configuring", help=MenuHelp("Continue configuring", "Return to the configuration menu")),
        MenuRow(
            "Discard changes",
            help=MenuHelp("Discard changes", "Exit without saving" if startup else "Keep using the current session and its existing configuration"),
        ),
    )
    if return_to_panel or not startup:
        rows += (MenuRow("Return with draft"),)
    if return_to_panel:
        summary = "Save settings and return to the startup panel."
    elif startup:
        summary = "Save the selected settings and start chatting."
    else:
        summary = "Prepare a replacement runtime and continue this conversation."
    while True:
        render(
            title="Save configuration" if return_to_panel else "Start session" if startup else "Apply configuration",
            subtitle="\n".join((summary, *details)),
            rows=rows,
            selected=selected,
        )
        event = read_event()
        selected, handled = navigate_menu(event, selected, len(rows))
        if handled:
            continue
        if event.action == MenuAction.BACK:
            return EditDecision.CONTINUE
        if event.action == MenuAction.QUIT:
            return EditDecision.KEEP_DRAFT
        if event.action != MenuAction.ACTIVATE:
            continue
        return tuple(EditDecision)[selected]

def review_configuration(snapshot: ConfigurationSnapshot, render, read_event) -> bool:
    selected = 0
    categories = group_mechanisms(snapshot)
    rows = [
        MenuRow("model.profile", snapshot.model_profile or "Not selected"),
        MenuRow("prompt", snapshot.prompt_label),
    ]
    rows.extend(
        MenuRow(category_label(category, snapshot), category_summary(mechanisms))
        for category, mechanisms in categories
    )
    rows.append(MenuRow("Back", help=MenuHelp("Back", "Return from configuration review")))
    while True:
        render(
            title="Configuration summary",
            subtitle=warnings(snapshot) or "Configuration is valid.",
            rows=tuple(rows),
            selected=selected,
        )
        event = read_event()
        selected, handled = navigate_menu(event, selected, len(rows))
        if handled:
            continue
        if event.action == MenuAction.QUIT:
            return True
        if event.action == MenuAction.BACK or selected == len(rows) - 1:
            return False
