"""Verify execution receipts only, never infer semantic correctness."""
from dataclasses import replace
import json
from hashlib import sha256
from .results import verify
from .artifacts import inspect_artifact
from fruitfly_agent.core.extensions.hooks import BEFORE_REQUEST
from fruitfly_agent.core.data_model import AgentToolResult, TextBlock
from fruitfly_agent.core.tool_runtime import AgentTool
from fruitfly_agent.core.tool_runtime.authorization import ToolPermission


def install(state, context, parameters, reviewer):
    port = state.components['task-review']

    def check_results(item, requirements, constraints):
        receipt = verify(item, requirements, constraints, port.text, parameters['max_visible_checks'])
        if item.get('artifact_name') and receipt['status'] == 'passed':
            evidence = [r for r in item['evidence'] if not item['required_tools'] or r['tool'] in item['required_tools']]
            artifact = inspect_artifact(context.work_products, item['artifact_name'], evidence, port.text)
            receipt.update(artifact=artifact, status=artifact['status'], scope=receipt['scope'] + ' and current artifact')
        return receipt

    port.bind(check_results)
    attempted = set()

    async def execute(ctx):
        args = port.bind_revision(ctx.args)
        quality = None
        if ctx.args.get('quality'):
            if not reviewer:
                raise ValueError('model review disabled')
            if ctx.signal and ctx.signal.is_set():
                raise ValueError('review interrupted')
            materials = port.materials(args, parameters['review_image_bytes'] > 0)
            identity = json.dumps(materials, sort_keys=True)
            key = sha256(identity.encode()).digest()
            if key in attempted:
                raise ValueError('review already requested for these materials')
            attempted.add(key)
            quality = await reviewer(context, parameters, materials, ctx.signal)
            if ctx.signal and ctx.signal.is_set():
                raise ValueError('review interrupted')
        view = port.check(args, quality)
        port.advance_revision(view)
        item = next(i for i in view['items'] if i['id'] == ctx.args['item_id'])
        return AgentToolResult([TextBlock(json.dumps(dict(revision=view['revision'], check=item['check'])))])

    tool = AgentTool(name='verify_progress', label='Verify progress', description=parameters['review'],
        permission=ToolPermission('task_state_write'), execution_mode='sequential', execute=execute,
        parameters=dict(type='object', properties=dict(expected_revision=dict(type='integer', minimum=1),
            item_id=dict(type='string'), **({'quality': dict(type='boolean')} if reviewer else {})), required=['item_id'], additionalProperties=False))
    hooks = state.config.hooks.clone()

    def prepare(event):
        event.tools = tuple(replace(t, hide_from_model=not port.active()) if t.name == tool.name else t
                            for t in event.tools)
        return event

    hooks.add(BEFORE_REQUEST, prepare, required=True)
    return replace(state, config=replace(state.config, hooks=hooks, tools=(*state.config.tools, tool)))
