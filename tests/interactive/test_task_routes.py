"""Operation inspection must never call the cancellation port."""
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from fruitfly_agent.interactive.contracts.commands import InteractiveCommand
from fruitfly_agent.interactive.terminal.features.tasks import tasks_handler


class TaskRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_inspection_cannot_cancel(self):
        service = SimpleNamespace(output=Mock(return_value='output'), cancel=AsyncMock())
        route = tasks_handler(operations=lambda: service)
        for args in [('operation', 'cancel', 'command-X'), ('operation', 'command-X', '-1')]:
            await route(InteractiveCommand('tasks', args))
        service.cancel.assert_not_awaited()
        service.output.assert_not_called()
        await route(InteractiveCommand('tasks', ('operation', 'command-X', '4')))
        service.output.assert_called_once_with('command-X', offset=4)
        await route(InteractiveCommand('tasks', ('cancel', 'command-X')))
        service.cancel.assert_awaited_once_with('command-X')
