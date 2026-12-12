"""Generic model form and secret input; the injected host owns persistence."""

import json
from dataclasses import replace
import os
import shutil
import textwrap

from fruitfly_agent.interactive.terminal.io.input import LineEditor

from fruitfly_agent.interactive.terminal.io.controls import cancellable_form
from .forms import FormIO, CANCELLED, select_field, step_progress
from fruitfly_agent.interactive.terminal.io.secret import read_secret
from fruitfly_agent.interactive.contracts.model_setup import ModelSetupOption, ModelSetupService
from fruitfly_agent.interactive.contracts.configuration import ConfigurationActionResult
from fruitfly_agent.interactive.terminal.io.input import read_field_line
from fruitfly_agent.interactive.terminal.io.menu import MenuAction, MenuRow, MenuHelp, navigate_menu


@cancellable_form
def run_model_setup(form: FormIO, service: ModelSetupService) -> None:
    drafts = {}
    while True:
        _, kind = form.choose_value(title='Add model · Choose access',
            subtitle='Choose how this model is billed and connected.',
            values=('api', 'subscription'), current='subscription',
            labels={'api': 'API', 'subscription': 'Subscription'})
        if kind is CANCELLED:
            return
        while True:
            option = _choose_service(form, tuple(o for o in service.options()
                if o.kind == ('subscription' if kind == 'subscription' else 'api')))
            if option is None:
                break
            if option.kind == 'subscription':
                from .model_connections import run_subscription_setup
                if run_subscription_setup(form, service.connections, option.option_id):
                    return
                continue
            previous = {}
            while True:
                field = service.field(option.option_id, 'protocol', previous)
                quit_requested, protocol = form.choose_value(title=f'Add model · {option.label} · Choose API protocol',
                    subtitle=field.description + '\nBack returns to service selection.',
                    values=field.choices, current=field.value)
                if quit_requested:
                    return
                if protocol is CANCELLED:
                    break
                key = (option.option_id, protocol)
                values = drafts.setdefault(key, {'protocol': str(protocol)})
                if previous and previous.get('protocol') != protocol:
                    for name in ('profile', 'model', 'context_window', 'max_output_tokens', 'api_key_env'):
                        old = service.field(option.option_id, name, previous)
                        if name not in values and name in previous and previous[name] != str(old.value or ''):
                            values[name] = previous[name]
                try:
                    values['sdk'] = str(service.field(option.option_id, 'sdk', values).value)
                except ValueError as exc:
                    form.apply(lambda: ConfigurationActionResult(f'Configuration error: {exc}'))
                    break
                status = _fill_model(form, service, option, values)
                if status in ('done', 'cancel'):
                    return
                previous = values


def _fill_model(form: FormIO, service: ModelSetupService, option: ModelSetupOption, values: dict) -> str:
    fields = tuple(service.field(option.option_id, field.name, values) for field in option.fields)
    text_fields = tuple(field for field in fields if field.kind not in ('bool', 'constant', 'json') and field.name != 'protocol')
    bool_fields = tuple(field for field in fields if field.kind == 'bool')
    json_fields = tuple(field for field in fields if field.kind == 'json')
    total = len(text_fields) + bool(bool_fields) + len(json_fields) + 1
    for step, field in enumerate(text_fields, 1):
        default = values.get(field.name, str(field.value or ''))
        _render_field(form, option.label, step, total, field.label, field.description + '\nType back to choose a protocol.',
                      f"Press Enter to use: {default}" if default else "")
        if field.kind == 'choice' or field.choices:
            choice = select_field(form, title=f'Add model · {field.label}', description=field.description,
                choices=field.choices, current=field.value)
            if choice is CANCELLED:
                return 'back'
            values[field.name] = str(choice)
            continue
        line = read_field_line(form.line_editor, field.label)
        if line is None or line.strip() == "/cancel":
            return 'cancel'
        if line.strip() == 'back':
            return 'back'
        values[field.name] = line.strip() or default
    if bool_fields:
        bool_fields = tuple(service.field(option.option_id, field.name, values) for field in bool_fields)
        selected = _capabilities(form, option.label,
            tuple(replace(field, value=field.value if len(field.choices) == 1 else
                values.get(field.name, str(field.value).lower()) == 'true') for field in bool_fields),
            len(text_fields) + 1, total)
        if selected is None:
            return 'cancel'
        values.update(selected)
    for step, field in enumerate(json_fields, len(text_fields) + bool(bool_fields) + 1):
        status = _edit_json(form, service, option, values, field, step, total)
        if status != 'done':
            return status
    _render_field(form, option.label, total, total, "API key",
                  "Enter your service's API key. Input is hidden and excluded from history.",
                  "Leave blank only when reusing an existing key.")
    secret = read_secret(form.input, form.output)
    if secret is None or secret == "/cancel":
        return 'cancel'
    defaults = json.dumps(service.defaults(option.option_id, values), ensure_ascii=False, indent=2)
    action = _review(form, f"Service: {option.label}\n" + "\n".join(f"{field.name if field.kind == 'bool' else field.label}: {values[field.name] or '(default)'}" for field in fields)
            + "\nRequest and transport defaults (confirm to save):\n" + defaults
            + "\nEmpty parameters use service defaults; capabilities alone do not enable thinking."
            + "\nAPI key: entered or reused (value hidden)\nOffline checks only; changes remain staged until saved.",
    )
    if action == "Stage model":
        form.apply(service.stage, option.option_id, values, secret)
    return 'done'


def _edit_json(form, service, option, values, field, step, total):
    default = values.get(field.name, str(field.value))
    notice = ''
    while True:
        _render_field(form, option.label, step, total, field.label, field.description +
            '\nType back to choose a protocol.' + ('\n' + notice if notice else ''),
            f'Press Enter to use: {default}')
        line = read_field_line(form.line_editor, field.label)
        if line is None or line.strip() == '/cancel':
            return 'cancel'
        if line.strip() == 'back':
            return 'back'
        candidate = {**values, field.name: line.strip() or default}
        try:
            service.defaults(option.option_id, candidate)
        except (TypeError, ValueError) as exc:
            notice = f'Configuration error: {exc}'
            continue
        values.update(candidate)
        return 'done'


def _choose_service(form: FormIO, options: tuple[ModelSetupOption, ...]) -> ModelSetupOption | None:
    quit_requested, chosen = form.choose_value(title='Add model · Choose a service',
        subtitle='API access uses your own API billing. Subscription connections use an existing plan.',
        values=tuple(item.option_id for item in options), current=None,
        labels={item.option_id: ('Subscription · ' if item.kind == 'subscription' else 'API · ') + item.label for item in options},
        details={item.option_id: item.description for item in options})
    if quit_requested or chosen is CANCELLED:
        return None
    return next(item for item in options if item.option_id == chosen)


def _review(form: FormIO, text: str):
    """Keep every reviewed default reachable on a short ANSI terminal."""
    if not form.renderer.ansi:
        return form.choose_value(title="Add model · Review", subtitle=text,
            values=("Cancel", "Stage model"), current="Cancel")[1]
    try:
        size = os.get_terminal_size(form.output.fileno())
    except (AttributeError, OSError, ValueError):
        size = shutil.get_terminal_size(fallback=(80, 24))
    width, count = max(16, size.columns - 2), max(1, size.lines - 14)
    lines = [part for line in text.splitlines() for part in (textwrap.wrap(line, width) or [''])]
    pages = [lines[start:start + count] for start in range(0, len(lines), count)]
    page = 0
    while True:
        quit_requested, action = form.choose_value(title="Add model · Review",
            subtitle=f"Review {page + 1}/{len(pages)} · Next/Previous to inspect all values\n" + '\n'.join(pages[page]),
            values=("Cancel", "Stage model", "Next page", "Previous page"), current="Cancel")
        if quit_requested or action not in ("Next page", "Previous page"):
            return action
        page = (page + (1 if action == "Next page" else -1)) % len(pages)


@cancellable_form
def add_model_on_connection(form: FormIO, connections, stage) -> None:
    _, connection = form.choose_value(title='Add model on API connection',
        subtitle='The model uses the connection endpoint and credentials.', values=connections, current=None)
    if connection is CANCELLED:
        return
    values = []
    for label in ('Model alias', 'API model ID', 'Context window', 'Maximum output tokens'):
        value = read_field_line(form.line_editor, label)
        if not value or value == '/cancel':
            return
        values.append(value.strip())
    try:
        context, output = int(values[2]), int(values[3])
    except ValueError:
        form.apply(lambda: ConfigurationActionResult('Context and output limits must be integers.'))
        return
    _, action = form.choose_value(title='Review model',
        subtitle=f'{values[0]} · {values[1]} · {connection} · context {context} · output {output}',
        values=('Cancel', 'Stage model'), current='Cancel')
    if action == 'Stage model':
        form.apply(stage, connection, values[0], values[1], context, output)


@cancellable_form
def configure_credential(form: FormIO, service: ModelSetupService, model_profile: str) -> None:
    if service.authentication_kind(model_profile) == 'account':
        from .model_connections import manage_connections
        manage_connections(form, service.connections)
        return
    _render_field(form, model_profile, 1, 1, "API key",
                  "Enter the key for this model. Input is hidden and excluded from history.", "",
                  title="Set API key", context="Model")
    secret = read_secret(form.input, form.output)
    if secret is None or secret == "/cancel":
        return
    _, action = form.choose_value(
        title="API key", subtitle="Value hidden. Save configuration before applying settings.",
        values=("Cancel", "Stage API key"), current="Cancel",
    )
    if action == "Stage API key":
        form.apply(service.stage_credential, model_profile, secret)


def _capabilities(form, service_label, fields, step, total):
    values = {field.name: bool(field.value) for field in fields}
    selected = len(fields)
    notice = ""
    while True:
        rows = tuple(MenuRow(field.label, help=MenuHelp(field.label, field.description + (" · required" if len(field.choices) == 1 else "")),
                             marker="✓" if values[field.name] else " ") for field in fields)
        form.renderer.render(title=f"Add model · {step_progress(step, total)} · capabilities",
            subtitle=f"Service: {service_label}\nChecked = true; unchecked = false. Choose capabilities your service supports.",
            rows=rows + (MenuRow("Continue", help=MenuHelp("Continue", "Keep these capabilities")),), selected=selected, notice=notice, help_panel=True,
            instructions=("↑↓ move · Space / Enter toggle · Continue to confirm · Esc / q cancel"
                          if form.renderer.ansi else f"Enter a number to toggle; choose {len(fields) + 1} to continue (blank selects highlighted). 'back' / q cancels."))
        event = form.menu_input.read_event()
        if event.action in (MenuAction.BACK, MenuAction.QUIT):
            return None
        selected, handled = navigate_menu(event, selected, len(rows) + 1)
        if handled or event.action not in (MenuAction.ACTIVATE, MenuAction.TOGGLE):
            continue
        if selected == len(fields):
            if event.action == MenuAction.ACTIVATE:
                return {name: str(value).lower() for name, value in values.items()}
            continue
        field = fields[selected]
        candidate = not values[field.name]
        if field.choices and candidate not in field.choices:
            notice = f"{field.label} is required by this harness."
        else:
            values[field.name] = candidate
            notice = ""


def _render_field(form, service_label, step, total, label, description, default_hint,
                  *, title="Add model", context="Service"):
    form.renderer.render(
        title=f"{title} · {step_progress(step, total)}",
        subtitle=f"{context}: {service_label}\n\n{label}\n{description}"
                 + (f"\n{default_hint}" if default_hint else ""),
        rows=(), selected=0,
        instructions="Enter to continue · /cancel to return without changes. Nothing is saved yet.",
    )
