"""Chat Completions adapter using the common bounded transport and replay ports."""
from __future__ import annotations

from dataclasses import replace
import json
from typing import Any, AsyncIterator
import asyncio

from fruitfly_agent.core.data_model import MediaCapabilities, AgentMessage, AssistantMessage, ProviderView, TextBlock, ThinkingBlock, ToolCallBlock, Usage
from fruitfly_agent.core.errors import FatalError, TaggedError
from fruitfly_agent.core.model_stream import StreamEvent, StreamDone, TextDelta, ThinkingDelta, ToolCallStart, ToolCallDelta
from .openai import OpenAIProvider, classify_error
from .chat_codec import convert_to_chat, chat_input_messages, ChatReasoning
from .media import project_media
from fruitfly_agent.core.data_model.media import MAX_MEDIA_BYTES
from .replay import wire_value
from .transport import AttemptDeadline, close_transport, retry_details


class ChatCompletionsProvider(OpenAIProvider):
    protocol = 'chat-completions'
    continuation_namespace = 'openai-chat'

    def __init__(self, *, audio: bool = False, audio_data_url: bool = False,
                 media_capabilities: MediaCapabilities | None = None, resolve_media=None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.media_capabilities = media_capabilities
        self.resolve_media = resolve_media
        if media_capabilities is not None:
            self.vision = media_capabilities.supports("image")
            audio = media_capabilities.supports("audio")
            if media_capabilities.video_types - {"video/mp4"}:
                raise ValueError("unsupported video_url type")
            if not audio_data_url and media_capabilities.audio_types - {"audio/wav", "audio/mpeg"}:
                raise ValueError("unsupported input_audio type")
        self.audio = audio
        self.audio_data_url = audio_data_url

    def input_measurement_scope(self) -> str:
        return json.dumps([super().input_measurement_scope(), self.audio, self.audio_data_url,
                           vars(self.media_capabilities) if self.media_capabilities else None], default=sorted, sort_keys=True)

    def input_estimation_messages(self, view: ProviderView) -> list[AgentMessage]:
        return chat_input_messages(project_media(view.messages, self.vision, audio=self.audio,
            capabilities=self.media_capabilities, resolve=self.resolve_media, measure=True))

    def _prepare_payload(self, view: ProviderView) -> tuple[dict[str, Any], ProviderView, list[dict[str, Any]], list[dict[str, Any]]]:
        effective = replace(view, model=view.model or self.model)
        self._service.validate(self.protocol, effective.model, self.request_options)
        tools = [{'type': 'function', 'function': {'name': t.name, 'description': t.description,
                  'parameters': t.parameters}} for t in view.tools if not t.hide_from_model]
        prefix = convert_to_chat(project_media(view.messages, self.vision, audio=self.audio,
                                 capabilities=self.media_capabilities, resolve=self.resolve_media),
                                 audio_data_url=self.audio_data_url, replay=self._replay.reader(effective, tools))
        token_field = self._service.chat_token_field
        request: dict[str, Any] = {**self.request_options, 'model': effective.model,
            'messages': [{'role': 'system', 'content': view.system_prompt}, *prefix],
            token_field: min(self.max_output_tokens, view.max_tokens) if view.max_tokens > 0 else self.max_output_tokens}
        if self._service.chat_stream_usage:
            request['stream_options'] = {'include_usage': True}
        if tools:
            request['tools'] = tools
            if self._service.parallel_control and self.parallel_tool_calls is not None:
                request['parallel_tool_calls'] = self.parallel_tool_calls
        if self.request_policy is not None:
            request = self.request_policy.prepare(request, self.connection_session)
        # Include the actual Chat envelope and any continuation fields. Stream the
        # encoder chunks to avoid building a second copy of the complete request.
        if any(isinstance(item.get("content"), list) for item in prefix):
            ceiling = 4 * ((MAX_MEDIA_BYTES + 2) // 3) + 1024**2
            size = 0
            for chunk in json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).iterencode(request):
                size += len(chunk.encode("utf-8"))
                if size > ceiling:
                    raise FatalError("Encoded media request exceeds byte limit", details={"kind": "media_too_large"})
        return request, effective, tools, prefix

    async def _stream_once(self, view: ProviderView, signal: asyncio.Event | None,
                           *, deadline: AttemptDeadline) -> AsyncIterator[StreamEvent]:
        request, effective, tools, prefix = self._prepare_payload(view)
        text: list[str] = []
        thinking: list[str] = []
        reasoning = ChatReasoning()
        refusal: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        finish: str | None = None
        usage = None
        stream = None
        try:
            deadline.switch_phase('connect_or_headers')
            stream = await deadline.wait(self._client.chat.completions.create(**request, stream=True), signal)
            deadline.switch_phase('stream')
            iterator = stream.__aiter__()
            while True:
                try:
                    chunk = await deadline.wait(iterator.__anext__(), signal)
                except StopAsyncIteration:
                    break
                if getattr(chunk, 'usage', None) is not None:
                    usage = chunk.usage
                for choice in getattr(chunk, 'choices', []) or []:
                    if getattr(choice, 'index', 0) != 0:
                        raise FatalError('Chat Completions supports one candidate per request')
                    finish = getattr(choice, 'finish_reason', None) or finish
                    delta = choice.delta
                    unknown = {key for key, value in wire_value(delta).items() if value
                        and key not in {'role', 'content', 'reasoning_content', 'reasoning', 'reasoning_details', 'refusal', 'tool_calls'}}
                    if unknown:
                        raise FatalError('Unsupported Chat Completions delta fields: ' + ', '.join(sorted(unknown)),
                            details={'diagnostics': {'failure_category': 'response_schema',
                                'evidence_kind': 'runtime_rule', 'fields': sorted(unknown)}})
                    for name, target, event_type in (('content', text, TextDelta),
                            ('refusal', refusal, TextDelta)):
                        part = getattr(delta, name, None)
                        if part:
                            if not isinstance(part, str):
                                raise FatalError('Unsupported Chat Completions delta: ' + name)
                            target.append(part)
                            deadline.progress()
                            yield event_type(part)
                    thought = reasoning.consume(wire_value(delta))
                    if thought:
                        thinking.append(thought)
                        deadline.progress()
                        yield ThinkingDelta(thought)
                    for part in getattr(delta, 'tool_calls', []) or []:
                        index = int(part.index)
                        if index not in calls:
                            calls[index] = {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}}
                        call = calls[index]
                        if getattr(part, 'id', None):
                            call['id'] = part.id
                        function = getattr(part, 'function', None)
                        if function is not None:
                            if getattr(function, 'name', None):
                                call['function']['name'] += function.name
                                deadline.progress()
                                yield ToolCallStart(call['id'], call['function']['name'])
                            if getattr(function, 'arguments', None):
                                call['function']['arguments'] += function.arguments
                                deadline.progress()
                                yield ToolCallDelta(function.arguments)
                        # Preserve protocol extension metadata attached to tool calls.
                        for key, value in wire_value(part).items():
                            if key not in {'index', 'id', 'type', 'function'} and value is not None:
                                call[key] = value
        except TaggedError as exc:
            deadline.note_error(exc)
            raise
        except Exception as exc:
            error = classify_error(exc, status_code=getattr(exc, 'status_code', None))
            error.details['diagnostics']['phase'] = deadline.phase
            error.details['failure']['stage'] = deadline.phase
            deadline.note_error(error)
            raise retry_details(exc, error) from exc
        finally:
            if stream is not None:
                await close_transport(stream.close(), self._policy.cleanup_timeout, deadline=deadline)
        deadline.switch_phase('assemble')
        if finish not in {'stop', 'tool_calls', 'length', 'content_filter'}:
            raise FatalError('Chat Completions stream ended without a supported finish reason')
        blocks: list[Any] = []
        if thinking:
            blocks.append(ThinkingBlock(''.join(thinking)))
        if text or refusal:
            blocks.append(TextBlock(''.join(text + refusal)))
        for call in calls.values():
            if not call['id'] or not call['function']['name']:
                raise FatalError('Incomplete Chat Completions tool call')
            try:
                arguments = json.loads(call['function']['arguments'] or '{}')
            except (ValueError, TypeError):
                arguments = {}
            blocks.append(ToolCallBlock(call['id'], call['function']['name'], arguments if isinstance(arguments, dict) else {}))
        if self.request_policy is not None and hasattr(self.request_policy, 'receipt'):
            self.service_usage.clear()
            self.service_usage.update(self.request_policy.receipt(usage))
        details = getattr(usage, 'completion_tokens_details', None)
        receipt = None if usage is None else Usage(
            input_tokens=int(getattr(usage, 'prompt_tokens', 0) or 0),
            output_tokens=int(getattr(usage, 'completion_tokens', 0) or 0),
            cache_read_tokens=int(getattr(getattr(usage, 'prompt_tokens_details', None), 'cached_tokens', 0) or 0),
            reasoning_tokens=getattr(details, 'reasoning_tokens', None))
        message = AssistantMessage(content=blocks, usage=receipt,
            stop_reason='length' if finish == 'length' else 'toolUse' if calls else 'stop')
        item: dict[str, Any] = {'role': 'assistant', 'content': ''.join(text) or None}
        item.update(reasoning.replay())
        if refusal:
            item['refusal'] = ''.join(refusal)
        if calls:
            item['tool_calls'] = list(calls.values())
        yield StreamDone(result=self._replay.attach(message, effective, tools, prefix, [item]))


__all__ = ['ChatCompletionsProvider']
