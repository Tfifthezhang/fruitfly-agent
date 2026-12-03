"""Request explicitly confirmed installation through a narrow host callback."""
from contextlib import asynccontextmanager
from dataclasses import replace
from uuid import uuid4

from fruitfly_agent.core.data_model import AgentToolResult, TextBlock
from fruitfly_agent.core.tool_runtime import AgentTool
from fruitfly_agent.core.tool_runtime.authorization import AuthorizationDecision, AuthorizationPrompt, ToolPermission
from fruitfly_agent.lab.catalog.tool_providers import TOOL_AUTHORIZATION_POLICIES


class SkillInspectionPolicy:
    @asynccontextmanager
    async def authorize(self, request, confirm, signal=None):
        source = request.arguments.get('source', '')
        scope = request.arguments.get('scope', '')
        if request.permission != ToolPermission('inspect-skill-source'):
            yield AuthorizationDecision(False, 'Skill inspection permission is missing')
            return
        prompt = AuthorizationPrompt(uuid4().hex, request.tool_name, 'inspect portable Skill source', (),
            f'Inspect requested Skill source {source} for {scope} installation?',
            'This inspection requires one-time approval')
        answer = await confirm(prompt, signal)
        yield AuthorizationDecision(answer == 'once', 'Skill inspection ' + answer)


def mount_install_skill_tool(state, request):
    async def execute(call):
        source = call.args['source']
        scope = call.args['scope']
        try:
            text = await request(source, scope, None, call.signal)
        except (OSError, RuntimeError, ValueError) as exc:
            return AgentToolResult(content=[TextBlock(str(exc))], is_error=True)
        return AgentToolResult(content=[TextBlock(text)])

    tool = AgentTool('install_skill', 'Install Skill', '', {
        'type': 'object', 'required': ['source', 'scope'], 'additionalProperties': False,
        'properties': {
            'source': {'type': 'string', 'minLength': 1, 'maxLength': 2048},
            'scope': {'type': 'string', 'enum': ['project', 'user']},
        }}, execute, execution_mode='sequential', permission=ToolPermission('inspect-skill-source'),
        requires_exclusive_batch=True)
    policies = {**state.components.get(TOOL_AUTHORIZATION_POLICIES, {}), tool.name: SkillInspectionPolicy()}
    host_tools = (*state.components.get('host-tools', ()), tool)
    return state.with_component(TOOL_AUTHORIZATION_POLICIES, policies).with_component('host-tools', host_tools)
