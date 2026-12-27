"""No local operation or implicit environment grant is available."""
from contextlib import asynccontextmanager
from fruitfly_agent.core.tool_runtime.authorization import AuthorizationDecision, ToolPermission

EXTERNAL = ToolPermission('interaction')


class ExternalOnly:
    def __init__(self, tools):
        self.names = frozenset(tool.name for tool in tools)

    @asynccontextmanager
    async def authorize(self, request, *, signal=None):
        yield AuthorizationDecision(request.permission == EXTERNAL and request.tool_name in self.names,
                                    'restricted to declared interaction tools')
