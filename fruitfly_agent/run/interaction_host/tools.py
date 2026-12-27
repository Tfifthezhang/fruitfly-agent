"""Gather calls after Core validation and authorization, then dispatch in model order."""
import asyncio
import inspect
from dataclasses import replace
from fruitfly_agent.core.config import ToolExecutionConfig
from fruitfly_agent.core.data_model.messages import AgentToolResult, TextBlock
from fruitfly_agent.core.extensions.hooks import AFTER_RESPONSE
from fruitfly_agent.core.extensions.callbacks import call_extension
from fruitfly_agent.core.tool_runtime import AgentTool
from fruitfly_agent.runtime_spec.interaction import receive, send
from .authorization import EXTERNAL, ExternalOnly


class BatchBridge:
    # Capacity is only for local argument preparation. The peer executes the
    # ordered batch, including when the selected local tool policy is sequential.
    capacity = 1024

    def __init__(self, stream):
        self.stream = stream
        self.serial = 0
        self.cancel_id = None
        self.failed = False
        self.expected = []
        self.calls = {}

    def bind(self, config, tools, policy):
        declarations = [AgentTool(t['name'], t['name'], t['description'], t['parameters'],
                                  self.execute, permission=EXTERNAL) for t in tools]
        self.limit = config.max_tool_calls_per_turn
        self.reset()
        hooks = config.hooks.clone()
        hooks.add(AFTER_RESPONSE, self.begin, required=True, priority=10**9)
        self.observer = config.on_tool_result
        self.follow_up = config.get_follow_up_messages
        return replace(config, tools=declarations, hooks=hooks, tool_authorizer=ExternalOnly(declarations),
                       tool_execution=ToolExecutionConfig(max_parallel=self.capacity),
                       get_follow_up_messages=self.follow if self.follow_up else None,
                       on_tool_result=self.observe, system_prompt=config.system_prompt + '\n\n' + policy)

    async def follow(self, context):
        messages = await call_extension(self.follow_up, context, label='get_follow_up_messages', default=[])
        if messages:
            self.reset()
        return messages

    def reset(self):
        self.remaining = self.limit

    def begin(self, event):
        ids = [c.id for c in event.assistant.tool_calls]
        if len(ids) != len(set(ids)) or len(ids) > self.capacity or any(not key for key in ids):
            raise ValueError('invalid external tool batch')
        self.expected = ids[:self.remaining]
        if self.remaining is not None and event.assistant.stop_reason != 'length':
            self.remaining -= len(self.expected)
        self.calls = {}
        self.waiting = {}
        self.rejected = set()

    async def observe(self, name, result, cancelled):
        # Rejected arguments or a blocked hook never enter execute().
        key = result.tool_call_id
        if not cancelled and key in self.expected and key not in self.calls:
            self.rejected.add(key)
            self.dispatch()
        if self.observer:
            observed = self.observer(name, result, cancelled)
            if inspect.isawaitable(observed):
                await observed

    async def execute(self, context):
        key = context.tool_call_id
        if key not in self.expected or key in self.calls:
            raise ValueError('unexpected external tool call')
        self.calls[key] = dict(id=key, name=context.name, arguments=context.args)
        pending = asyncio.get_running_loop().create_future()
        self.waiting[key] = pending
        self.dispatch()
        return await pending

    def dispatch(self):
        if not self.calls or len(self.calls) + len(self.rejected) != len(self.expected):
            return
        ordered = [self.calls[k] for k in self.expected if k in self.calls]
        self.serial += 1
        key = 'batch-' + str(self.serial)
        try:
            send(self.stream, 'tool_calls', key, calls=ordered)
            reply = receive(self.stream, 'tool_results', 'cancel')
            if reply['type'] == 'cancel':
                self.cancel_id = reply['request_id']
                raise asyncio.CancelledError
            if reply['request_id'] != key or [r['id'] for r in reply['results']] != [c['id'] for c in ordered]:
                raise ValueError('mismatched external results')
            for row in reply['results']:
                self.waiting[row['id']].set_result(AgentToolResult(
                    [TextBlock(row['content'])], is_error=row['is_error'], terminate=row['terminate']))
        except (Exception, asyncio.CancelledError):
            # A broken transport is terminal. Tool effects must never be retried.
            self.failed = self.cancel_id is None
            for future in self.waiting.values():
                future.cancel()
