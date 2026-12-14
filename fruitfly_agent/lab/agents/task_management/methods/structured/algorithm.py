"""Expose revision-checked operations and bounded, request-local reminders."""
import inspect
import json
from dataclasses import replace

from fruitfly_agent.core.data_model import CustomMessage
from fruitfly_agent.core.extensions.hooks import HookRegistry, BEFORE_RUN, BEFORE_REQUEST, BEFORE_RUN_END
from ...contracts import ProgressActions, ReviewPort
from ...service import TaskService
from ...views import focus_view
from .tools import tools
from .completion import audit


def install(state, context, parameters):
    service = TaskService(context.task_store, context.session, parameters, context.resources)
    config = state.config
    hooks = config.hooks.clone() if config.hooks else HookRegistry(session=context.session)
    steps = followups = 0

    def start(event):
        nonlocal steps, followups
        steps = followups = 0
        service.reconcile()
        return event

    def prepare(event):
        nonlocal steps
        service.index.excluded.update(t.name for t in event.tools if t.permission and
                                      t.permission.operation in ('task_state_read', 'task_state_write'))
        steps += 1
        service.reconcile()
        view = service.snapshot()
        service.request_revision = view['revision']
        event.messages = [m for m in event.messages if not (
            isinstance(m, CustomMessage) and m.kind in ('task-review', 'failure-feedback'))]
        event.tools = tuple(replace(t, hide_from_model=not view['revision']) if t.name in {
            'get_plan', 'record_progress', 'request_user_input'} else t for t in event.tools)
        results = [m for m in event.messages if m.role == 'toolResult']
        if len(results) >= 2 and all(m.is_error for m in results[-2:]):
            event.messages = [*event.messages, CustomMessage('failure-feedback', parameters['recovery'])]
        if view.get('status') in ('active', 'review_required', 'blocked') and (
                steps == 1 or steps % parameters['progress_reminder_interval'] == 0):
            event.messages = [*event.messages, CustomMessage('task-review', parameters['review'] +
                ' ' + json.dumps({k: view[k] for k in ('revision', 'status', 'pending_sources', 'unknown')}))]
        return event

    async def follow(ctx):
        nonlocal followups
        if config.get_follow_up_messages:
            previous = config.get_follow_up_messages(ctx)
            previous = await previous if inspect.isawaitable(previous) else previous
            if previous:
                return previous
        view = service.snapshot()
        if not view['revision'] or view.get('paused'):
            return []
        last = ctx.messages[-1]
        report = audit(view, last.text if last.role == 'assistant' else '')
        if (followups < parameters['max_completion_followups'] and (
                report['unsupported_claims'] or report['unbound_sources'] or
                (report['outstanding'] and view.get('status') in ('active', 'review_required')
                 and not any(i['status'] == 'waiting_for_user' for i in view['items'])))
                and not (ctx.signal and ctx.signal.is_set())
                and not ctx.tool_denied_count and not ctx.tool_budget_skipped_count
                and not ctx.tool_output_skipped_count and not any(m.role == 'toolResult' and m.is_error
                    for m in ctx.messages[-4:])):
            followups += 1
            return [CustomMessage('task-follow-up', parameters['review'] + ' ' + json.dumps(dict(
                revision=view['revision'], **report,
                available_evidence=service.index.recent(5))))]
        return []

    def finish(event):
        if event.result.stop_reason in ('aborted', 'error') or event.result.is_error:
            service.interrupt()
        elif (event.result.stop_reason == 'stop' and event.result.diagnostics
              and event.result.diagnostics.termination_reason == 'model_complete'):
            service.finish_response()
            if service.snapshot()['revision'] and event.result.messages:
                last = event.result.messages[-1]
                if last.role == 'assistant':
                    service.record_audit(audit(service.snapshot(), last.text))
        return event

    hooks.on(BEFORE_RUN_END, finish)
    hooks.add(BEFORE_RUN, start, required=True)
    hooks.add(BEFORE_REQUEST, prepare, required=True)
    config_out = replace(config, hooks=hooks, tools=(*config.tools, *tools(service, parameters)),
                         get_follow_up_messages=follow)
    actions = ProgressActions(service.snapshot, service.history, service.control)
    review = ReviewPort(service.bind, service.check, lambda: bool(service.snapshot()['revision']),
                        service.review_input, service.index.text, service.bind_revision, service.advance_revision)
    return (replace(state, config=config_out).with_component('task-progress', actions)
            .with_component('task-focus', lambda limit: focus_view(service, limit))
            .with_component('task-review', review)
            .with_component('task-validation', service))
