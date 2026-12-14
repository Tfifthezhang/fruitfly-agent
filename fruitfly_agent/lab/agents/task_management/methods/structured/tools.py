"""Tool schemas and revision-aware responses."""
import json
from ...diagnostics import diagnosis
from fruitfly_agent.core.data_model import AgentToolResult, TextBlock
from fruitfly_agent.core.tool_runtime import AgentTool
from fruitfly_agent.core.tool_runtime.authorization import ToolPermission


def tools(service, settings):
    text = dict(type='string')
    strings = dict(type='array', items=text)
    revision = dict(expected_revision=dict(type='integer', minimum=0))
    item = dict(**revision, item_id=text)
    spec = dict(type='object', properties=dict(id=text, description=text, dependencies=strings,
        response_only=dict(type='boolean'), expected_text_sha256=text, expected_json=text, artifact_name=text, required_tools=strings, requires_check=dict(type='boolean')), required=['id', 'description'], additionalProperties=False)

    def make(name, instruction, properties, required, operation):
        async def execute(ctx):
            try:
                if permission == 'task_state_write':
                    state = operation(service.bind_revision(ctx.args))
                    service.advance_revision(state)
                else:
                    state = operation(ctx.args)
            except ValueError as error:
                view = service.snapshot()
                detail = dict(**diagnosis(error, view, ctx.args), current_revision=view['revision'],
                              pending_sources=view.get('pending_sources', []),
                              available_evidence=service.index.recent(8))
                raise ValueError(json.dumps(detail)) from error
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
            data['available_evidence'] = service.index.recent(8)
            if ctx.args.get('item_id'):
                current = next((i for i in items if i['id'] == ctx.args['item_id']), None)
                if not current:
                    raise ValueError('unknown work item')
                if name == 'get_plan':
                    data.update(items=[current], next_offset=None)
                data.update(actual_status=current['status'], check=current.get('check'))
            return AgentToolResult([TextBlock(json.dumps(data, ensure_ascii=False))])
        permission = 'task_state_read' if name == 'get_plan' else 'task_state_write'
        return AgentTool(name=name, label=name.replace('_', ' '), description=settings[instruction],
            permission=ToolPermission(permission), execution_mode='sequential', execute=execute,
            parameters=dict(type='object', properties=properties, required=list(required), additionalProperties=False))

    return (
        make('update_plan', 'planning', dict(**revision, objective=text, new_objective=dict(type='boolean'),
            message_actions=dict(type='array', items=dict(type='object', properties=dict(
                source=text, kind=dict(type='string', enum=['question', 'feedback', 'constraint',
                    'requirement', 'correction', 'confirmation', 'new_objective', 'uncertain']), text=text),
                required=['source', 'kind'], additionalProperties=False)),
            affected_items=strings, questions=strings, constraints=strings, requirements=strings, acknowledge=strings, reviewed_calls=strings, items=dict(type='array', items=spec)),
            (), service.plan),
        make('get_plan', 'read', dict(item_id=text, source=text, offset=dict(type='integer', minimum=0)), (), lambda _: service.snapshot()),
        make('record_progress', 'progress', dict(**item, note=text, evidence_refs=strings,
            status=dict(type='string', enum=['in_progress', 'reviewing', 'completed', 'needs_revision',
                'blocked', 'failed'])), ['item_id', 'status'], service.progress),
        make('request_user_input', 'request', dict(**item, note=text, request_kind=dict(type='string',
            enum=['clarification', 'decision', 'resource', 'review'])), ['item_id', 'note', 'request_kind'],
            lambda args: service.progress(dict(args, status='waiting_for_user'))))


