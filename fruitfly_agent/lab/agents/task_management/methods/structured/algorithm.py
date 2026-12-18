"""Expose revision-checked operations and bounded, request-local reminders."""
import inspect
import json
from dataclasses import replace

from fruitfly_agent.core.data_model import CustomMessage
from fruitfly_agent.core.extensions.hooks import HookRegistry, BEFORE_RUN, BEFORE_REQUEST, BEFORE_RUN_END
from ...contracts import ProgressActions, ReviewPort
from ...service import TaskService
from ...views import current_work, focus_view
from .tools import PLAN_TOOLS, tools
from .completion import audit


def install(state, context, parameters):
    service = TaskService(context.task_store, context.session, parameters, context.resources)
    config = state.config
    hooks = config.hooks.clone() if config.hooks else HookRegistry(session=context.session)
    review = last_notice = last_pending = None
    followups = 0

    def start(event):
        nonlocal followups, review
        followups = 0
        review = None
        service.reconcile()
        return event

    def prepare(event):
        nonlocal last_notice, review, last_pending
        service.index.excluded.update(t.name for t in event.tools if t.permission and
                                      t.permission.operation in ('task_state_read', 'task_state_write'))
        review = None
        service.reconcile()
        view = service.snapshot()
        service.request_revision = view['revision']
        event.messages = [m for m in event.messages if not (
            isinstance(m, CustomMessage) and m.kind in ('task-review', 'failure-feedback'))]
        event.tools = tuple(replace(t, hide_from_model=not view['revision']) if t.name in PLAN_TOOLS else t for t in event.tools)
        results = [m for m in event.messages if m.role == 'toolResult']
        if len(results) >= 2 and all(m.is_error for m in results[-2:]):
            feedback = parameters['recovery']
            if any(block.type == 'toolCall' and block.id == results[-1].tool_call_id
                   and block.name == 'update_plan' for message in event.messages
                   if message.role == 'assistant' for block in message.content):
                feedback += ' ' + json.dumps(dict(plan_exists=bool(view['revision']),
                    current_revision=view['revision'], get_plan_available=bool(view['revision'])))
            event.messages = [*event.messages, CustomMessage('failure-feedback', feedback)]
        pending = (view.get('id'), frozenset(view.get('pending_sources', ())), frozenset(view.get('unknown', ())))
        if not any(pending[1:]):
            last_pending = None
        if view.get('status') in ('active', 'review_required', 'blocked'):
            position = view.get('progress_after', 0)
            count, _ = service.index.observed(position, 1)
            item = current_work(view)
            interrupted = item and item['status'] == 'interrupted'
            marker = (view['id'], position, item['id'] if interrupted else None,
                      count // parameters['progress_reminder_interval'])
            changed = any(pending[1:]) and pending != last_pending
            if changed or (marker != last_notice and (marker[-1] or interrupted)):
                if changed:
                    last_pending = pending
                review = parameters['recovery' if interrupted else 'progress']
                summary = focus_view(service, 6, review)
                payload = {k: summary[k] for k in ('revision', 'status', 'current_task', 'review',
                    'pending_sources', 'unknown', 'observed_evidence', 'available_evidence') if k in summary}
                for key, value in list(payload.items()):
                    if isinstance(value, list) and len(value) > 5:
                        payload[key] = value[:5]
                        payload['omitted'] = 'Use get_plan'
                event.messages = [*event.messages, CustomMessage('task-review', json.dumps(payload))]
                last_notice = marker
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
    review_port = ReviewPort(service.bind, service.check, lambda: bool(service.snapshot()['revision']),
                        service.review_input, service.index.text, service.bind_revision, service.advance_revision)
    return (replace(state, config=config_out).with_component('task-progress', actions)
            .with_component('task-focus', lambda limit: focus_view(service, limit, review))
            .with_component('task-review', review_port)
            .with_component('task-validation', service))
