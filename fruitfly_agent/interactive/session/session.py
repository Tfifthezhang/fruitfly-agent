"""UI-independent interactive application layer over the stable Core loop."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Callable

from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.core.data_model import AgentLoopResult, AgentMessage, UserMessage, ImageBlock, TextBlock, InputBlock, MediaBlock, MediaCapabilities, ResourceMediaSource
import base64
from fruitfly_agent.core.data_model.media import UserContent, normalize_input, input_label, image_bytes
from fruitfly_agent.core.context import ContextPipeline
from fruitfly_agent.core.extensions.protocols import SessionLike
from fruitfly_agent.core.loop import run_agent_loop

from fruitfly_agent.interactive.session.core_bridge import CoreEventBridge
from fruitfly_agent.interactive.interaction.dispatch import EventDispatcher
from fruitfly_agent.interactive.contracts.events import EventSink
from fruitfly_agent.interactive.contracts.events import (
    InteractiveEvent,
    RunActivityChanged,
    RunFinished,
    RunStarted,
)
from fruitfly_agent.interactive.contracts.models import (
    ConversationMessage,
    InteractiveMechanism,
    InteractiveExecutionEnvironment,
    ToolServiceStatus,
    InteractiveStatus,
)
from fruitfly_agent.interactive.session.conversation import conversation_snapshot


RunLoop = Callable[..., Awaitable[AgentLoopResult]]


class InteractiveSession:
    """Own conversation state and expose prompt/events instead of terminal I/O."""

    def __init__(
        self,
        config: AgentLoopConfig,
        *,
        context_pipeline: ContextPipeline | None = None,
        messages: Sequence[AgentMessage] = (),
        working_directory: str | Path = ".",
        session_path: str | Path = "",
        mechanisms: Sequence[str] = (),
        mechanism_details: Sequence[InteractiveMechanism] = (),
        execution_environment: InteractiveExecutionEnvironment | None = None,
        tool_services: Callable[[], tuple[ToolServiceStatus, ...]] | None = None,
        tool_categories: Mapping[str, str] | None = None,
        event_sink: EventSink | None = None,
        run_loop: RunLoop = run_agent_loop,
        trace_capacity: int = 200,
        load_attachment: Callable[[str], MediaBlock] | None = None,
        register_media: Callable[[bytes, str, str], str] | None = None,
        vision: bool | None = None,
        media_capabilities: MediaCapabilities | None = None,
    ) -> None:
        self._messages = list(messages)
        self._load_attachment = load_attachment
        self._register_media = register_media
        self._vision = vision
        self._media_capabilities = media_capabilities
        self._run_loop = run_loop
        self._working_directory = str(Path(working_directory).resolve())
        self._session_path = str(session_path)
        self._mechanisms = tuple(mechanisms)
        self._mechanism_details = tuple(mechanism_details)
        self._execution_environment = execution_environment
        self._tool_services = tool_services
        self._run_lock = asyncio.Lock()
        self._active_signal: asyncio.Event | None = None
        self._active_task: asyncio.Task[AgentLoopResult] | None = None
        self._cancel_handle: asyncio.TimerHandle | None = None
        self._accepting_steering = False
        self._steering: deque[UserMessage] = deque()
        self._dispatcher = EventDispatcher(
            event_sink,
            trace_capacity=trace_capacity,
        )
        self._bridge = CoreEventBridge(self._dispatcher, tool_categories)
        self._config, self._context_pipeline = self._bridge.instrument(
            self._with_interactive_steering(config),
            context_pipeline,
        )

    def canonical_items(self):
        """Committed messages with IDs; UI drafts never alter this transcript."""
        if self._config.session is not None:
            return tuple(self._config.session.context_items())
        from fruitfly_agent.core.data_model import ContextItem
        return tuple(ContextItem(id=f"memory:{i}", message=m) for i,m in enumerate(self._messages))

    @property
    def messages(self) -> list[AgentMessage]:
        return list(self._messages)

    def conversation(self) -> tuple[ConversationMessage, ...]:
        """Read canonical history without exposing mutable Core messages."""
        return conversation_snapshot(item.message for item in self.canonical_items())

    @property
    def status(self) -> InteractiveStatus:
        connection = getattr(self._config.provider, 'connection_status', {})
        return InteractiveStatus(
            model_connection=connection.get('integration', ''),
            model_account=connection.get('account_label', ''),
            output_reserve=connection.get('output_reserve'),
            output_limit_enforced=connection.get('output_enforced'),
            service_usage=dict(getattr(self._config.provider, 'service_usage', {})) or None,
            model=self._config.model,
            working_directory=self._working_directory,
            session_path=self._session_path,
            message_count=self._message_count(),
            tool_names=tuple(tool.name for tool in self._config.tools or ()),
            mechanisms=self._mechanisms,
            mechanism_details=self._mechanism_details,
            execution_environment=self._execution_environment,
            tool_services=self._tool_services() if self._tool_services is not None else (),
            **{**{"context_window": self._config.context_window,
                  "max_output_tokens": self._config.max_tokens}, **self._bridge.context_status},
        )

    async def emit_frontend_event(self, event) -> None:
        from fruitfly_agent.interactive.contracts.events import AuxiliaryModelActivity
        if isinstance(event, AuxiliaryModelActivity):
            await self._dispatcher.emit_auxiliary(event)
        else:
            await self._dispatcher.emit(event)

    async def emit_model_activity(self, *, phase, component_id='', model_role='', request_id='', batch=0, total=0, text=''):
        from fruitfly_agent.interactive.contracts.events import AuxiliaryModelActivity
        await self._dispatcher.emit_auxiliary(AuxiliaryModelActivity(run_id='', phase=phase,
            subject=component_id, component_id=component_id, model_role=model_role,
            request_id=request_id, batch=batch, total=total, text=text))

    def set_event_sink(self, sink: EventSink | None) -> None:
        self._dispatcher.set_sink(sink)

    def trace(self, limit: int = 12) -> list[InteractiveEvent]:
        return self._dispatcher.trace(limit)

    @property
    def running(self) -> bool:
        return self._active_signal is not None

    def cancel(self) -> bool:
        """Signal cancellation, then interrupt the owned run after a short grace."""

        if self._active_signal is None:
            return False
        self._active_signal.set()
        self._accepting_steering = False
        if self._active_task is not None and self._cancel_handle is None:
            task = self._active_task
            def interrupt():
                if not task.done():
                    task.cancel()
            self._cancel_handle = asyncio.get_running_loop().call_later(0.05, interrupt)
        return True

    def validate_input(self, prompt: UserContent) -> UserContent:
        prompt = normalize_input(prompt, vision=self._vision)
        if isinstance(prompt, list) and self._media_capabilities is not None:
            for block in prompt:
                if isinstance(block, MediaBlock) and not self._media_capabilities.accepts(block.media_type):
                    raise ValueError("active model cannot receive this media")
        validate = getattr(self._config.provider, 'validate_input', None)
        if callable(validate):
            validate(prompt)
        return prompt

    @property
    def attachments_available(self) -> bool:
        return self._load_attachment is not None

    def load_attachment(self, path: str) -> MediaBlock:
        if self._load_attachment is None:
            raise ValueError('this host does not provide a local attachment reader')
        image = self._load_attachment(path)
        self.validate_input([image])
        return image

    def _user_message(self, prompt: UserContent) -> UserMessage:
        if self._register_media is not None and isinstance(prompt, list):
            blocks: list[InputBlock] = []
            for block in prompt:
                if isinstance(block, MediaBlock) and not isinstance(block, ImageBlock):
                    raw = base64.b64decode(block.data, validate=True)
                    identity = self._register_media(raw, block.media_type, "user-attachment")
                    blocks.append(type(block)(source=ResourceMediaSource(identity), media_type=block.media_type, metadata=block.metadata))
                    continue
                blocks.append(block)
                if isinstance(block, ImageBlock):
                    resource = self._register_media(image_bytes(block), block.media_type, 'user-attachment')
                    blocks.append(TextBlock(f'Media resource: {resource}'))
            return UserMessage(content=blocks)
        return UserMessage(content=prompt)

    def steer(self, prompt: UserContent) -> bool:
        """Inject one user message before the next Provider request."""

        prompt = self.validate_input(prompt)
        if self._active_signal is None or not self._accepting_steering:
            return False
        self._steering.append(UserMessage(content=prompt))
        return True

    async def submit(self, prompt: UserContent) -> AgentLoopResult:
        prompt = self.validate_input(prompt)
        async with self._run_lock:
            signal = asyncio.Event()
            self._active_signal = signal
            self._accepting_steering = True
            self._dispatcher.begin_run()
            self._bridge.begin_run()
            try:
                user_message = self._user_message(prompt)
                self._append_user_message(user_message)
                self._messages.append(user_message)
                await self._dispatcher.emit(
                    RunStarted(
                        run_id="",
                        prompt=input_label(prompt),
                        model=self._config.model,
                        message_count=self._message_count(),
                    )
                )
                self._active_task = asyncio.create_task(self._run_loop(
                    self._config,
                    self._messages,
                    signal=signal,
                    context_pipeline=self._context_pipeline,
                ))
                if signal.is_set():
                    self.cancel()
                external_cancellation = False
                try:
                    result = await self._active_task
                except asyncio.CancelledError:
                    external_cancellation = bool(asyncio.current_task().cancelling())
                    result = self._bridge.last_result or AgentLoopResult(
                        messages=list(self._messages), stop_reason="aborted", model=self._config.model,
                    )
                self._bridge.finish_run(result)
                self._accepting_steering = False
                self._active_signal = None
                self._messages = list(result.messages)
                await self._dispatcher.emit(
                    RunActivityChanged(
                        run_id="",
                        phase="finalizing",
                    )
                )
                await self._dispatcher.emit(
                    RunFinished(
                        run_id="",
                        stop_reason=result.stop_reason,
                        model=result.model,
                        turn_count=result.turn_count,
                        tool_call_count=result.tool_call_count,
                        input_tokens=result.usage.input_tokens,
                        output_tokens=result.usage.output_tokens,
                        is_error=result.is_error,
                        error_details=result.error_details,
                    )
                )
                if external_cancellation:
                    raise asyncio.CancelledError
                return result
            finally:
                self._active_signal = None
                self._active_task = None
                if self._cancel_handle is not None:
                    self._cancel_handle.cancel()
                    self._cancel_handle = None
                self._accepting_steering = False
                self._steering.clear()
                self._dispatcher.end_run()

    def _with_interactive_steering(
        self,
        config: AgentLoopConfig,
    ) -> AgentLoopConfig:
        previous = config.get_steering_messages
        previous_follow_up = config.get_follow_up_messages

        async def drain(context) -> list[AgentMessage]:
            messages: list[AgentMessage] = []
            if previous is not None:
                result = previous(context)
                if hasattr(result, "__await__"):
                    result = await result
                messages.extend(result)
            while self._steering:
                messages.append(self._user_message(self._steering.popleft().content))
            return messages

        async def follow_up(context) -> list[AgentMessage]:
            messages: list[AgentMessage] = []
            if previous_follow_up is not None:
                result = previous_follow_up(context)
                if hasattr(result, "__await__"):
                    result = await result
                messages.extend(result)
            # Input received during the final model response still belongs to
            # this run. A follow-up causes Core to make another request.
            while self._steering:
                messages.append(self._user_message(self._steering.popleft().content))
            if not messages:
                self._accepting_steering = False
            return messages

        return replace(
            config,
            get_steering_messages=drain,
            get_follow_up_messages=follow_up,
        )

    def _append_user_message(self, message: UserMessage) -> None:
        session: SessionLike | None = self._config.session
        if session is not None:
            session.append("message", {"message": message.to_dict()})

    def _message_count(self) -> int:
        """Count committed conversation records independently of model context."""
        if self._config.session is not None:
            return sum(entry.type == "message" for entry in self._config.session.read_all())
        return len(self._messages)


__all__ = ["EventSink", "InteractiveSession", "InteractiveStatus"]
