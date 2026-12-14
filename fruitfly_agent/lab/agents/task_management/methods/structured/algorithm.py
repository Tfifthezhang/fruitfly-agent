"""Expose revision-checked operations and bounded, request-local reminders."""
import inspect
import json
from dataclasses import replace

from fruitfly_agent.core.data_model import AgentToolResult, CustomMessage, TextBlock
from fruitfly_agent.core.extensions.hooks import HookRegistry, BEFORE_RUN, BEFORE_REQUEST, BEFORE_RUN_END
from fruitfly_agent.core.tool_runtime import AgentTool
from fruitfly_agent.core.tool_runtime.authorization import ToolPermission
from ...service import TaskService


def tools(service, settings):
    text = dict(type='string')
    strings = dict(type='array', items=text)
    revision = dict(expected_revision=dict(type='integer', minimum=0))
    item = dict(**revision, item_id=text)
    spec = dict(type='object', properties=dict(id=text, description=text, dependencies=strings,
        required_tools=strings, requires_check=dict(type='boolean')), required=['id', 'description'], additionalProperties=False)

    def make(name, instruction, properties, required, operation):
        async def execute(ctx):
            state = operation(ctx.args)
            offset = ctx.args.get('offset', 0)
            items = state.get('items', [])
            data = {k: v for k, v in state.items() if k not in ('items', 'sources')}
            data['count'] = len(items)
            if name == 'get_plan':
                data['items'] = items[offset:offset+10]
                data['next_offset'] = offset + 10 if offset + 10 < len(items) else None
                if ctx.args.get('source'):
                    return AgentToolResult([TextBlock(json.dumps(service.source_page(
                        ctx.args['source'], offset), ensure_ascii=False))])
                data['recent_results'] = [dict(source=k, call=v[0], error=v[1], tool=v[3])
                    for k, v in list(service.facts()[1].items())[-10:]]
            else:
                data = {k: data[k] for k in ('revision', 'status', 'event', 'count', 'pending_sources')}
            return AgentToolResult([TextBlock(json.dumps(data, ensure_ascii=False))])
        permission = 'task_state_read' if name == 'get_plan' else 'task_state_write'
        return AgentTool(name=name, label=name.replace('_', ' '), description=settings[instruction],
            permission=ToolPermission(permission), execution_mode='sequential', execute=execute,
            parameters=dict(type='object', properties=properties, required=list(required), additionalProperties=False))

    return (
        make('update_plan', 'planning', dict(**revision, objective=text, new_objective=dict(type='boolean'),
            constraints=strings, requirements=strings, acknowledge=strings, reviewed_calls=strings, items=dict(type='array', items=spec)),
            revision, service.plan),
        make('get_plan', 'read', dict(source=text, offset=dict(type='integer', minimum=0)), (), lambda _: service.snapshot()),
        make('record_progress', 'progress', dict(**item, note=text, evidence_refs=strings,
            status=dict(type='string', enum=['in_progress', 'reviewing', 'completed', 'needs_revision',
                'blocked', 'failed'])), [*item, 'status'], service.progress),
        make('request_user_input', 'request', dict(**item, note=text, request_kind=dict(type='string',
            enum=['clarification', 'decision', 'resource', 'review'])), [*item, 'note', 'request_kind'],
            lambda args: service.progress(dict(args, status='waiting_for_user'))))


def install(state, context, parameters):
    service = TaskService(context.task_store, context.session, parameters)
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
        service.check_available = any(t.name == 'verify_progress' for t in event.tools)
        steps += 1
        service.reconcile()
        view = service.snapshot()
        event.messages = [m for m in event.messages if not (
            isinstance(m, CustomMessage) and m.kind in ('task-review', 'failure-feedback'))]
        event.tools = tuple(replace(t, hide_from_model=not view['revision']) if t.name in {
            'get_plan', 'record_progress', 'request_user_input', 'verify_progress'} else t for t in event.tools)
        results = [m for m in event.messages if m.role == 'toolResult']
        if len(results) >= 2 and all(m.is_error for m in results[-2:]):
            event.messages = [*event.messages, CustomMessage('failure-feedback', parameters['recovery'])]
        if view.get('status') in ('active', 'review_required', 'blocked') and (
                steps == 1 or steps % parameters['progress_reminder_interval'] == 0 or view['pending_sources']):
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
        if (followups < parameters['max_completion_followups'] and view.get('status') == 'active'
                and not (ctx.signal and ctx.signal.is_set())
                and not ctx.tool_denied_count and not ctx.tool_budget_skipped_count
                and not ctx.tool_output_skipped_count and not any(m.role == 'toolResult' and m.is_error
                    for m in ctx.messages[-4:])):
            followups += 1
            return [CustomMessage('task-follow-up', parameters['review'])]
        return []

    def finish(event):
        if event.result.stop_reason in ('aborted', 'error') or event.result.is_error:
            service.interrupt()
        return event

    hooks.on(BEFORE_RUN_END, finish)
    hooks.add(BEFORE_RUN, start, required=True)
    hooks.add(BEFORE_REQUEST, prepare, required=True)
    config_out = replace(config, hooks=hooks, tools=(*config.tools, *tools(service, parameters)),
                         get_follow_up_messages=follow)
    from ...contracts import ProgressActions
    actions = ProgressActions(service.snapshot, service.history, service.control)
    return (replace(state, config=config_out).with_component('task-progress', actions)
            .with_component('task-review', service.check)
            .with_component('task-validation', service))
