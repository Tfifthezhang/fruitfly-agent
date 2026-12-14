"""Keep rows and their navigation actions together as optional controls change."""
from typing import Any
from fruitfly_agent.interactive.contracts.configuration import ConfigurationSnapshot
from fruitfly_agent.interactive.terminal.io.menu import MenuRow, MenuHelp
from .presentation import category_description, category_label, category_summary, group_mechanisms


def configuration_rows(snapshot: ConfigurationSnapshot, setup: Any, back_detail: str, *, network: bool,
                       restore: bool, review: bool) -> tuple[tuple[MenuRow, ...], tuple[tuple[str, str], ...]]:
    categories = group_mechanisms(snapshot)
    model_facts = (('Draft model', snapshot.model_profile or 'Not selected'), ('Catalog', snapshot.model_catalog))
    model_status = 'Not selected' if snapshot.model_profile is None else 'Credential status unavailable'
    if setup is not None and snapshot.model_profile in snapshot.model_profiles:
        try:
            model_status = setup.credential_status(snapshot.model_profile)
            describe = getattr(setup, 'describe_model', None)
            if describe is not None:
                model_facts += tuple(describe(snapshot.model_profile))
        except (OSError, TypeError, ValueError):
            model_status = 'Model details unavailable; open Model to inspect setup.'
    rows = [
        MenuRow("Model", value=snapshot.model_profile or "Select a model", section='Core',
            help=MenuHelp('Model', 'Select the executor model or configure its connection.',
                status=model_status, facts=model_facts,
                note='Use /model in chat to save and switch the model directly.')),
        MenuRow("Base prompt", value=snapshot.prompt_label, section='Core',
            help=MenuHelp('Base prompt', 'Preview an instruction before selecting it.',
                facts=(('Draft prompt', snapshot.prompt_label),))),
    ]
    rows.extend(
        MenuRow(
            category_label(category, snapshot),
            value=category_summary(mechanisms),
            section='Runtime',
            help=MenuHelp(category_label(category, snapshot), category_description(mechanisms),
                facts=tuple((item.label, 'Enabled' if item.enabled else 'Disabled') for item in mechanisms),
                note='Draft values. Review changes before saving.'),
        )
        for category, mechanisms in categories
    )
    actions = [('model', ''), ('prompt', ''), *(('category', key) for key, _ in categories)]

    def add(key: str, row: MenuRow) -> None:
        actions.append((key, ''))
        rows.append(row)

    if network:
        add('network', MenuRow('Network and proxy', section='System',
            help=MenuHelp('Network and proxy', 'Choose direct or proxy routes for each service.')))
    if len(snapshot.profiles) > 1:
        add('profile', MenuRow("Switch profile", snapshot.selected_profile, section='System',
            help=MenuHelp('Profile', 'Select which configuration profile to edit.',
                          facts=(('Draft profile', snapshot.selected_profile),))))
    if snapshot.changed and review:
        add('review', MenuRow("Review changes", section='System',
            help=MenuHelp('Review changes', 'Review pending edits and write destinations before saving.')))
    if snapshot.problems or snapshot.warnings:
        messages = dict.fromkeys((*snapshot.warnings, *(p.message for p in snapshot.problems)))
        add('problems', MenuRow("Configuration issues", str(len(snapshot.problems) or len(snapshot.warnings)),
            section='System', help=MenuHelp('Configuration issues', '\n'.join(messages), status='Needs attention')))
    if restore:
        add('restore', MenuRow("Restore default configuration", section='System',
            help=MenuHelp("Restore default configuration", "Stage default harness settings; keep model and credentials")))
    add('done', MenuRow("Done", section='System', help=MenuHelp("Done", back_detail)))
    return tuple(rows), tuple(actions)


def prompt_rows(snapshot: ConfigurationSnapshot, expanded: set[str]) -> tuple[list[MenuRow], list[tuple[str, str]]]:
    labels = dict(snapshot.prompt_option_labels)
    groups = snapshot.prompt_option_groups or (
        ("prompts", "Prompts", snapshot.prompt_options, False),
    )
    rows, actions = [], []
    for group_id, label, references, collapsible in groups:
        if collapsible:
            current = labels.get(snapshot.prompt_reference) if snapshot.prompt_reference in references else None
            rows.append(MenuRow(label + (" ▴" if group_id in expanded else " ▾"),
                                current or f"{len(references)} available", marker="✓" if current else " "))
            actions.append(("expand", group_id))
            if group_id not in expanded:
                continue
        for reference in references:
            rows.append(MenuRow(("  " if collapsible else "") + labels.get(reference, reference),
                                help=MenuHelp(labels.get(reference, reference), "Preview before applying"), marker="✓" if reference == snapshot.prompt_reference else " "))
            actions.append(("prompt", reference))
    rows.append(MenuRow("Back", help=MenuHelp("Back", "Return to configuration")))
    actions.append(("back", ""))
    return rows, actions
