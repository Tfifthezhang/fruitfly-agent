"""Verify execution receipts only, never infer semantic correctness."""
from dataclasses import replace
import json
from fruitfly_agent.core.data_model import AgentToolResult, TextBlock
from fruitfly_agent.core.tool_runtime import AgentTool
from fruitfly_agent.core.tool_runtime.authorization import ToolPermission


def install(state, context, parameters):
    check = state.components['task-review']

    def verify(item, requirements, constraints):
        evidence = item['evidence']
        missing = sorted(set(item['required_tools']) - {r['tool'] for r in evidence})
        status = 'unavailable' if not evidence else 'failed' if missing else 'passed'
        return dict(status=status, scope='successful execution only', missing_tools=missing,
                    sources=[r['source'] for r in evidence[:parameters['max_visible_checks']]],
                    unchecked=[*requirements, *constraints])

    async def execute(ctx):
        view = check(ctx.args, verify)
        item = next(i for i in view['items'] if i['id'] == ctx.args['item_id'])
        return AgentToolResult([TextBlock(json.dumps(dict(revision=view['revision'], check=item['check'])))])

    tool = AgentTool(name='verify_progress', label='Verify progress', description=parameters['review'],
        permission=ToolPermission('task_state_write'), execution_mode='sequential', execute=execute,
        parameters=dict(type='object', properties=dict(expected_revision=dict(type='integer', minimum=1),
            item_id=dict(type='string')), required=['expected_revision', 'item_id'], additionalProperties=False))
    return replace(state, config=replace(state.config, tools=(*state.config.tools, tool)))
