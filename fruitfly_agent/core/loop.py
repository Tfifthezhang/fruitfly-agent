"""Run FruitFlyAgent requests, tools, and bounded context recovery.

Tool lookup, argument, blocking, and execution failures become error tool
results. Provider failures enter context recovery or end with a structured
AgentLoopResult. A response with stop_reason="length" does not execute its
tool calls; each receives an error result. A tool batch terminates only when
every result requests termination.

Ordinary callback failures use the defaults documented at their call sites.
Task cancellation propagates. See README.md for runtime rules and the owning
module guides for hook, context, and Session contracts.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict
import traceback
import uuid
from typing import Any

from .config import AgentLoopConfig
from .observation import FailureInfo, ObservationContext, bind_observation, current_observation, operation
from .session.observations import session_observer
from .context_runtime import (
    append_message as _append,
    check_budget as _check_budget,
    initialize_context_items,
    is_context_overflow,
    recover_from_overflow,
    snapshot,
    measure_context, restore_context_state,
)
from .context import ContextPipeline, ContextReducer
from .data_model.runtime import AgentLoopContext, ProviderView
from .errors import FatalError, OverflowError, RetryableError, TaggedError
from .extensions.hooks import (
    AFTER_RESPONSE,
    BEFORE_REQUEST,
    BEFORE_RUN,
    BEFORE_RUN_END,
    REQUEST_PREPARED,
    RequestPreparedEvent,
    AfterResponseEvent,
    BeforeRequestEvent,
    BeforeRunEndEvent,
    BeforeRunEvent,
    HookRegistry,
)
from .extensions.protocols import Provider
from .model_stream import StreamActivity
from .tool_runtime.execution import execute_tool_batch
from .extensions.callbacks import call_extension
from .data_model.messages import (
    AgentLoopResult,
    LoopDiagnostics,
    AgentMessage,
    AssistantMessage,
    StopReason,
    TextBlock,
    ToolResultMessage,
    Usage,
)

logger = logging.getLogger(__name__)

_MAX_CONSECUTIVE_TRUNCATED_RESPONSES = 3
_MAX_PARTIAL_STREAM_RETRIES = 2
_PARTIAL_STREAM_RETRY_BACKOFF_SECONDS = (0.5, 1.5)


def _is_retryable_partial_delivery(error: Any) -> bool:
    """Return True for a RetryableError that failed mid-stream before commit."""
    if not isinstance(error, RetryableError) or not isinstance(error.details, dict):
        return False
    if error.details.get("timeout_kind") in {"total_timeout", "cleanup_timeout", "stall_timeout"}:
        return False
    failure = error.details.get("failure")
    if isinstance(failure, dict) and failure.get("retry_disposition") == "partial_delivery":
        return True
    diag = error.details.get("diagnostics")
    attempts_list = diag.get("attempts") if isinstance(diag, dict) else None
    return (
        isinstance(attempts_list, list)
        and bool(attempts_list)
        and bool(attempts_list[-1].get("content_delivered"))
    )

_TRUNCATED_TOOL_ERROR = (
    "Tool call {name} was NOT executed: the response hit the output token limit, "
    "so its arguments may be truncated. Re-issue the tool call with complete arguments."
)


async def run_agent_loop(
    config: AgentLoopConfig,
    messages: list[AgentMessage],
    *,
    signal: asyncio.Event | None = None,
    context_pipeline: ContextPipeline | ContextReducer | None = None,
) -> AgentLoopResult:
    observer = session_observer(config.session, config.on_observation)
    with bind_observation(ObservationContext(sink=observer, run_id=uuid.uuid4().hex)):
        with operation('agent.run') as observed:
            result = await _run_agent_loop(config, messages, signal=signal, context_pipeline=context_pipeline)
            if result.is_error:
                observed.fail(FailureInfo('core', 'agent.run', 'run.failed', 'runtime_rule'))
            elif result.stop_reason == 'aborted':
                observed.state = 'cancelled'
            return result


async def _run_agent_loop(
    config: AgentLoopConfig,
    messages: list[AgentMessage],
    *,
    signal: asyncio.Event | None = None,
    context_pipeline: ContextPipeline | ContextReducer | None = None,
) -> AgentLoopResult:
    """Return structured loop failures; propagate task cancellation."""
    canonical_items = initialize_context_items(config.session, messages)
    ctx = AgentLoopContext(
        system_prompt=config.system_prompt,
        messages=list(messages),
        tools=list(config.tools or []),
        env=config.env,
        session=config.session,
        context_window=config.context_window,
        context_budget=config.context_budget,
        max_context_recovery_attempts=config.max_context_recovery_attempts,
        model=config.model,
        max_tokens=config.max_tokens,
        canonical_items=canonical_items,
        signal=signal,
        context_meter=config.context_meter, provider=config.provider,
    )
    try:
        check_writer = getattr(ctx.session, 'check_writable', None)
        if callable(check_writer):
            check_writer()
        ctx.context_state = restore_context_state(config.session)
        return await _run(config, ctx, signal, context_pipeline)
    except asyncio.CancelledError:
        pending_calls = {}
        for message in ctx.messages:
            if isinstance(message, AssistantMessage):
                pending_calls.update({call.id: call for call in message.tool_calls})
            elif isinstance(message, ToolResultMessage):
                pending_calls.pop(message.tool_call_id, None)
        for call in pending_calls.values():
            _append(ctx, ToolResultMessage(
                tool_call_id=call.id, is_error=True,
                content=[TextBlock("Run interrupted before a tool outcome was recorded; effects may have occurred. Do not automatically replay.")],
            ))
        result = AgentLoopResult(
            messages=list(ctx.messages), stop_reason="aborted", model=ctx.model, usage=ctx.usage,
            canonical_messages=[item.message for item in ctx.canonical_items],
            turn_count=ctx.turn_count, tool_call_count=ctx.tool_call_count,
            diagnostics=_diagnostics(config, ctx, 'cancelled'),
        )
        _record_run_end(ctx, result)
        # Cancellation remains cancellation. Hosts may observe the committed
        # snapshot, but active end hooks cannot turn it into success.
        hooks = config.hooks or HookRegistry(session=ctx.session)
        await hooks.emit(BEFORE_RUN_END, BeforeRunEndEvent(result=result))
        raise
    except Exception as exc:  # noqa: BLE001 — return unexpected loop failures
        logger.error("agent loop crashed: %s", exc, exc_info=True)
        result = AgentLoopResult(
            messages=ctx.messages,
            stop_reason="error",
            canonical_messages=[item.message for item in ctx.canonical_items],
            model=ctx.model,
            turn_count=0,
            tool_call_count=0,
            usage=ctx.usage,
            is_error=True,
            error_details={
                **(exc.details if isinstance(exc, TaggedError) and isinstance(exc.details, dict) else {}),
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
                "model": ctx.model,
                "context_window": ctx.context_window,
            },
            diagnostics=_diagnostics(config, ctx, 'runtime_error'),
        )
        _record_run_end(ctx, result)
        return result


async def _run(
    config: AgentLoopConfig,
    ctx: AgentLoopContext,
    signal: asyncio.Event | None,
    context_pipeline: ContextPipeline | ContextReducer | None,
) -> AgentLoopResult:
    hooks = config.hooks or HookRegistry(session=ctx.session)
    provider = config.provider

    await _start_run(ctx, hooks)

    turn_count = 0
    tool_call_count = 0
    truncated_responses = 0
    continuation_responses = 0
    termination_reason = 'turn_budget_exhausted'

    # Outer loop: turns (steering + follow-up can extend a turn).
    while config.max_turns is None or turn_count < config.max_turns:
        if _aborted(signal):
            return await _finish(config, ctx, hooks, "aborted", turn_count, tool_call_count)
        turn_count += 1
        ctx.turn_count = turn_count
        turn_tool_call_count = 0
        ctx.turn_tool_call_count = 0
        termination_reason = 'model_complete'

        follow_up_used = False
        first_iteration = True
        partial_stream_retries = 0
        # Inner loop: tool calls until the model stops calling tools.
        while True:
            if _aborted(signal):
                return await _finish(config, ctx, hooks, "aborted", turn_count, tool_call_count)

            # --- prepare_next_turn: per-request context/model swap ---
            # failure default: None → no swap this iteration
            if not first_iteration and config.prepare_next_turn is not None:
                prepared = await call_extension(config.prepare_next_turn, ctx, label="prepare_next_turn", default=None)
                if prepared is not None:
                    if prepared.model:
                        ctx.model = prepared.model
                    if prepared.provider is not None:
                        provider = prepared.provider
                        ctx.provider = provider

            # Steering messages injected before the next assistant response
            # (the callback must drain — return each message once).
            # failure default: [] → nothing injected
            if config.get_steering_messages is not None:
                for message in await call_extension(
                    config.get_steering_messages,
                    ctx,
                    label="get_steering_messages",
                    default=[],
                ):
                    _append(ctx, message)
            first_iteration = False

            # Re-check after callbacks — an abort set during prepare_next_turn
            # or steering must prevent the next request.
            if _aborted(signal):
                return await _finish(config, ctx, hooks, "aborted", turn_count, tool_call_count)

            try:
                with operation('request.prepare'):
                    request_ctx = await _prepare_request(ctx, hooks, context_pipeline, signal)
            except FatalError as exc:
                if not isinstance(exc.details, dict) or exc.details.get('kind') != 'context_budget_exhausted':
                    raise
                return await _finish(config, ctx, hooks, 'error', turn_count, tool_call_count,
                    is_error=True, error_details={**exc.details, 'error': str(exc)},
                    termination_reason='context_budget_exhausted')
            if request_ctx is None:
                return await _finish(config, ctx, hooks, "aborted", turn_count, tool_call_count)

            assistant: AssistantMessage | TaggedFailure
            preflight = ctx.measurement is not None and not ctx.context_budget.fits(ctx.context_window, ctx.measurement)
            if preflight:
                assistant = TaggedFailure(OverflowError('request exceeds the measured context budget',
                    details={'preflight': True, 'measurement': asdict(ctx.measurement)}))
            else:
                ctx.provider_attempt_count += 1
                with operation('model.request', origin='provider', component_id='executor', model_role='executor', request_id=uuid.uuid4().hex) as observed:
                    assistant = await _stream_once(provider, request_ctx, signal, ctx)
                    if isinstance(assistant, TaggedFailure):
                        details = getattr(assistant.error, 'details', None)
                        raw = details.get('failure') if isinstance(details, dict) else None
                        observed.fail(FailureInfo.from_dict(raw) if isinstance(raw, dict) else
                            FailureInfo('provider', 'model.request', exception_type=type(assistant.error).__name__))
            # A cooperative Provider can finish the stream during cancellation.
            # Discard the uncommitted response before accepting tool calls.
            if _aborted(signal) or (isinstance(assistant, AssistantMessage) and assistant.stop_reason == 'aborted'):
                return await _finish(config, ctx, hooks, 'aborted', turn_count, tool_call_count)
            if isinstance(assistant, TaggedFailure):
                with operation('context.recovery', origin='context'):
                    handled = await _handle_failure(assistant, ctx, hooks, context_pipeline)
                if not preflight:
                    ctx.provider_failure_count += 1
                retrying_partial = (
                    not preflight
                    and handled is not None
                    and partial_stream_retries < _MAX_PARTIAL_STREAM_RETRIES
                    and _is_retryable_partial_delivery(assistant.error)
                )
                _append_session_record(
                    ctx,
                    "context_preflight_failed" if preflight else "provider_attempt_failed",
                    {
                        "attempt": ctx.provider_attempt_count,
                        "model": ctx.model,
                        "error_kind": type(assistant.error).__name__,
                        "error": _bounded_session_text(str(assistant.error)),
                        "disposition": "partial_retry" if retrying_partial else ("terminal" if handled is not None else "recovered"),
                        **({'diagnostics': assistant.error.details['diagnostics']}
                           if isinstance(assistant.error.details, dict) and 'diagnostics' in assistant.error.details else {}),
                    },
                )
                if retrying_partial:
                    delay = _PARTIAL_STREAM_RETRY_BACKOFF_SECONDS[min(partial_stream_retries, len(_PARTIAL_STREAM_RETRY_BACKOFF_SECONDS) - 1)]
                    partial_stream_retries += 1
                    await asyncio.sleep(delay)
                    if _aborted(signal):
                        return await _finish(config, ctx, hooks, "aborted", turn_count, tool_call_count)
                    continue
                if handled is not None:
                    return await _finish(
                        config, ctx, hooks,
                        stop_reason="error",
                        turn_count=turn_count,
                        tool_call_count=tool_call_count,
                        is_error=True,
                        error_details=handled,
                    )
                continue  # ladder handled it: retry this iteration

            partial_stream_retries = 0
            with operation('response.process'):
                assistant = await _record_response(ctx, hooks, assistant)

            # Truncated responses must not execute any tool calls in the batch.
            if assistant.stop_reason == "length":
                ctx.tool_output_skipped_count += len(assistant.tool_calls)
                _record_truncated_calls(ctx, assistant)
                truncated_responses += 1
                if truncated_responses >= _MAX_CONSECUTIVE_TRUNCATED_RESPONSES:
                    return await _finish(
                        config, ctx, hooks, "error", turn_count, tool_call_count,
                        is_error=True,
                        error_details={
                            "kind": "output_limit",
                            "error": "consecutive truncated response limit reached",
                            "attempts": truncated_responses,
                            "model": ctx.model,
                        },
                    )
                continue

            truncated_responses = 0

            tool_calls = assistant.tool_calls
            if not tool_calls:
                if assistant.continue_turn:
                    continuation_responses += 1
                    if config.max_turns is not None and continuation_responses >= config.max_turns:
                        return await _finish(config, ctx, hooks, 'error', turn_count, tool_call_count,
                            is_error=True, error_details={'kind': 'continuation_limit',
                                'error': 'consecutive non-final response limit reached'})
                    continue
                break  # inner loop done; poll follow-up

            continuation_responses = 0

            remaining = len(tool_calls) if config.max_tool_calls_per_turn is None else max(0, config.max_tool_calls_per_turn - turn_tool_call_count)
            with operation('tool.batch', origin='tool'):
                batch_results, terminate = await execute_tool_batch(
                    ctx, assistant, config, hooks, signal, max_calls=remaining,
                )
            executed = min(remaining, len(tool_calls))
            tool_call_count += executed
            ctx.tool_call_count = tool_call_count
            turn_tool_call_count += executed
            ctx.turn_tool_call_count = turn_tool_call_count
            for result in batch_results:
                _append(ctx, result)
            if terminate:
                return await _finish(config, ctx, hooks, "stop", turn_count, tool_call_count,
                                     termination_reason='tool_terminated')
            if executed < len(tool_calls):
                ctx.tool_budget_skipped_count += len(tool_calls) - executed
                termination_reason = 'tool_budget_exhausted'
                _append_session_record(ctx, 'budget_exhausted', {
                    'resource': 'tool_calls', 'scope': 'turn', 'turn': turn_count,
                    'limit': config.max_tool_calls_per_turn, 'used': turn_tool_call_count,
                    'skipped': len(tool_calls) - executed})
                break

        # Agent would stop here. Follow-up messages keep it going.
        # failure default: [] → no follow-up
        if config.get_follow_up_messages is not None:
            follow_ups = await call_extension(config.get_follow_up_messages, ctx, label="get_follow_up_messages", default=[])
            if follow_ups:
                for message in follow_ups:
                    _append(ctx, message)
                follow_up_used = True
                termination_reason = 'turn_budget_exhausted'
        if not follow_up_used:
            # failure default: False → continue (the outer loop is bounded by max_turns)
            if config.should_stop_after_turn is not None:
                if await call_extension(config.should_stop_after_turn, ctx, label="should_stop_after_turn", default=False):
                    break
            break

    return await _finish(config, ctx, hooks, "stop", turn_count, tool_call_count,
                         termination_reason=termination_reason)


# ---------------------------------------------------------------------------
# internals
# ---------------------------------------------------------------------------


def _record_truncated_calls(ctx: AgentLoopContext, assistant: AssistantMessage) -> None:
    """Pair each skipped truncated call with its error result without executing tools."""
    for tc in assistant.tool_calls:
        _append(
            ctx,
            ToolResultMessage(
                tool_call_id=tc.id,
                content=[TextBlock(text=_TRUNCATED_TOOL_ERROR.format(name=tc.name))],
                is_error=True,
            ),
        )


async def _start_run(ctx: AgentLoopContext, hooks: HookRegistry) -> None:
    """Commit start-hook changes and the run identity before entering the turn loop."""
    # --- before_run: generic run-boundary extension point ---
    event = await hooks.run(
        BEFORE_RUN, BeforeRunEvent(messages=ctx.messages, system_prompt=ctx.system_prompt, model=ctx.model)
    )
    ctx.messages = event.messages
    ctx.system_prompt = event.system_prompt
    ctx.model = event.model
    ctx.session_run_id = current_observation().run_id or uuid.uuid4().hex
    _append_session_record(
        ctx,
        "start",
        {"model": ctx.model, "initial_message_count": len(ctx.messages)},
    )
    await hooks.emit(
        BEFORE_RUN, BeforeRunEvent(messages=ctx.messages, system_prompt=ctx.system_prompt, model=ctx.model)
    )


async def _prepare_request(
    ctx: AgentLoopContext,
    hooks: HookRegistry,
    context_pipeline: ContextPipeline | ContextReducer | None,
    signal: asyncio.Event | None,
) -> BeforeRequestEvent | None:
    """Commit request changes and observations; return no request after cancellation."""
    check_writer = getattr(ctx.session, 'check_writable', None)
    if callable(check_writer):
        check_writer()
    # --- request preparation ---
    # Active changes are committed to ctx before budgeting so the
    # reducer and provider see the same prompt/messages/tools/model.
    request_ctx = _request_ctx(ctx)
    with operation('request.hooks'):
        request_event = await hooks.run(BEFORE_REQUEST, request_ctx)
        ctx.system_prompt = request_event.system_prompt
        ctx.messages = list(request_event.messages)
        ctx.tools = list(request_event.tools)
        ctx.model = request_event.model
        ctx.max_tokens = request_event.max_tokens
        await hooks.emit(BEFORE_REQUEST, request_event)

    # Core owns the fixed context order. Generic request hooks run first;
    # Lab transformations then prepare the final projection for budgeting.
    if isinstance(context_pipeline, ContextPipeline):
        with operation('context.prepare', origin='context'):
            await context_pipeline.prepare(ctx)

    with operation('context.measure', origin='context'):
        await measure_context(ctx)

    # --- reduction budget check before every Provider request ---
    with operation('context.reduce', origin='context'):
        await _check_budget(ctx, hooks, context_pipeline)
    if _aborted(signal):
        return None

    # Rebuild after compaction because it may replace ctx.messages.
    request_ctx = _request_ctx(ctx)

    estimate = None
    source = ""
    has_estimator = context_pipeline is not None and (
        not isinstance(context_pipeline, ContextPipeline)
        or context_pipeline.reduction_stage is not None
    )
    if context_pipeline is not None and has_estimator:
        try:
            value = context_pipeline.estimate(snapshot(ctx, "budget"))
            if type(value) is int and value >= 0:
                estimate = value
                source = str(getattr(context_pipeline, "estimate_source", "context reducer"))
        except Exception:
            logger.warning("request context estimate unavailable", exc_info=True)
    with operation('context.measure', origin='context'):
        await measure_context(ctx)
    if ctx.measurement is not None:
        estimate, source = ctx.measurement.input_tokens, ctx.measurement.source
        _append_session_record(ctx, 'input_measurement', {**asdict(ctx.measurement),
            'context_window': ctx.context_window,
            'effective_input_capacity': ctx.context_budget.capacity(ctx.context_window, ctx.measurement.output_reserve),
            'reduction_trigger_ratio': ctx.context_budget.trigger_ratio,
            'reduction_target_ratio': ctx.context_budget.target_ratio,
            'fits_working_budget': ctx.context_budget.fits(ctx.context_window, ctx.measurement)})
    prepared = RequestPreparedEvent(ctx.model, ctx.context_window, ctx.max_tokens,
                                    estimate, source, time.time())
    _append_session_record(ctx, "request_context", asdict(prepared))
    await hooks.emit(REQUEST_PREPARED, prepared)
    if _aborted(signal):
        return None

    check_writer = getattr(ctx.session, 'check_writable', None)
    if callable(check_writer):
        check_writer()
    measured = ctx.measurement
    if (measured is None or measured.input_tokens is None
            or ctx.context_budget.capacity(ctx.context_window, measured.output_reserve) == 0):
        raise FatalError('input measurement unavailable or output reserve leaves no model input capacity',
            details={'kind': 'context_budget_exhausted',
                     'measurement': asdict(measured) if measured is not None else None,
                     'context_window': ctx.context_window})
    return request_ctx


async def _record_response(
    ctx: AgentLoopContext, hooks: HookRegistry, assistant: AssistantMessage,
) -> AssistantMessage:
    """Commit the hook-adjusted response and receipt before notifying observers."""
    response_event = await hooks.run(
        AFTER_RESPONSE, AfterResponseEvent(assistant=assistant)
    )
    assistant = response_event.assistant
    _append(ctx, assistant)
    ctx.tool_request_count += len(assistant.tool_calls)
    ctx.last_input_tokens = assistant.usage.input_tokens if assistant.usage else None
    if ctx.measurement is not None and ctx.context_meter is not None:
        observe = getattr(ctx.context_meter, 'observe', None)
        if callable(observe):
            try:
                observe(ctx.measurement, assistant.usage, ctx.provider)
            except Exception:
                logger.warning('input measurement observation failed', exc_info=True)
    response_event.receipt_timestamp = time.time()
    _append_session_record(ctx, "request_receipt", {
        "model": ctx.model, "input_tokens": ctx.last_input_tokens,
        "timestamp": response_event.receipt_timestamp,
    })
    ctx.overflow_attempt = 0
    ctx.usage = Usage(
        input_tokens=ctx.usage.input_tokens + (assistant.usage.input_tokens if assistant.usage else 0),
        output_tokens=ctx.usage.output_tokens + (assistant.usage.output_tokens if assistant.usage else 0),
        cache_read_tokens=ctx.usage.cache_read_tokens + (assistant.usage.cache_read_tokens if assistant.usage else 0),
        cache_creation_tokens=ctx.usage.cache_creation_tokens + (assistant.usage.cache_creation_tokens if assistant.usage else 0),
        reasoning_tokens=(assistant.usage.reasoning_tokens if ctx.provider_attempt_count == 1 and assistant.usage else
            ctx.usage.reasoning_tokens + assistant.usage.reasoning_tokens
            if assistant.usage and ctx.usage.reasoning_tokens is not None and assistant.usage.reasoning_tokens is not None else None),
    )
    await hooks.emit(AFTER_RESPONSE, response_event)

    return assistant


class TaggedFailure:
    """A provider failure carried back from _stream_once."""

    def __init__(self, error: Any) -> None:
        self.error = error


def _request_ctx(ctx: AgentLoopContext) -> BeforeRequestEvent:
    return BeforeRequestEvent(
        system_prompt=ctx.system_prompt,
        messages=list(ctx.messages),
        tools=list(ctx.tools),
        model=ctx.model,
        max_tokens=ctx.max_tokens,
    )


async def _stream_once(
    provider: Provider, request_ctx: BeforeRequestEvent,
    signal: asyncio.Event | None, ctx: AgentLoopContext,
) -> AssistantMessage | TaggedFailure:
    """Run one provider stream; returns AssistantMessage or TaggedFailure."""
    # Pass only the public ProviderView fields to the model adapter.
    view = ProviderView(
        system_prompt=request_ctx.system_prompt,
        messages=request_ctx.messages,
        tools=request_ctx.tools,
        model=request_ctx.model,
        max_tokens=request_ctx.max_tokens,
    )
    stream = None
    try:
        stream = provider(view, signal=signal)
        async for event in stream:
            if isinstance(event, StreamActivity):
                _append_session_record(ctx, "provider_activity", asdict(event))
        return await stream.result()
    except asyncio.CancelledError:
        raise
    except OverflowError as exc:
        return TaggedFailure(exc)
    except RetryableError as exc:
        return TaggedFailure(exc)
    except FatalError as exc:
        return TaggedFailure(exc)
    # failure default: any other provider failure (sync call, mid-stream
    # raise from a lab stream, ...) → structured end via the fatal path.
    except Exception as exc:  # noqa: BLE001
        logger.warning("provider failed (isolated): %s", exc)
        return TaggedFailure(FatalError(f"{type(exc).__name__}: {exc}"))
    finally:
        if stream is not None:
            await stream.aclose()


async def _handle_failure(
    failure: TaggedFailure,
    ctx: AgentLoopContext,
    hooks: HookRegistry,
    context_pipeline: ContextPipeline | ContextReducer | None,
) -> dict | None:
    """Route context failures to the context runtime, others to fatal end."""
    error = failure.error
    if is_context_overflow(error, ctx, context_pipeline):
        return await recover_from_overflow(error, ctx, hooks, context_pipeline)
    return {
        "kind": error.details.get("kind", type(error).__name__) if isinstance(error.details, dict) else type(error).__name__,
        **({"usage": error.details["usage"]} if isinstance(error.details, dict) and "usage" in error.details else {}),
        "error": str(error),
        "model": ctx.model,
        **({'failure': error.details['failure']} if isinstance(error.details, dict) and 'failure' in error.details else {}),
        **({'diagnostics': error.details['diagnostics']}
           if isinstance(error.details, dict) and 'diagnostics' in error.details else {}),
        **({"timeout_kind": error.details["timeout_kind"]}
           if isinstance(error.details, dict) and "timeout_kind" in error.details else {}),
    }


async def _finish(
    config: AgentLoopConfig,
    ctx: AgentLoopContext,
    hooks: HookRegistry,
    stop_reason: StopReason,
    turn_count: int,
    tool_call_count: int,
    *,
    is_error: bool = False,
    error_details: dict | None = None,
    termination_reason: str | None = None,
) -> AgentLoopResult:
    reason = termination_reason or ('cancelled' if stop_reason == 'aborted' else
        (error_details or {}).get('termination_reason') or
        ('output_limit' if (error_details or {}).get('kind') == 'output_limit' else
         'provider_error' if is_error else 'model_complete'))
    result = AgentLoopResult(
        messages=ctx.messages,
        stop_reason=stop_reason,
        canonical_messages=[item.message for item in ctx.canonical_items],
        model=ctx.model,
        turn_count=turn_count,
        tool_call_count=tool_call_count,
        usage=ctx.usage,
        is_error=is_error,
        error_details=error_details,
        diagnostics=_diagnostics(config, ctx, reason),
    )
    end_event = await hooks.run(BEFORE_RUN_END, BeforeRunEndEvent(result=result))
    result = end_event.result  # active handlers may rewrite the final result
    await hooks.emit(BEFORE_RUN_END, end_event)
    _record_run_end(ctx, result)
    return result


def _record_run_end(ctx: AgentLoopContext, result: AgentLoopResult) -> None:
    _append_session_record(ctx, "end", {
        "stop_reason": result.stop_reason,
        "model": result.model,
        "turn_count": result.turn_count,
        "tool_call_count": result.tool_call_count,
        "provider_attempt_count": ctx.provider_attempt_count,
        "provider_failure_count": ctx.provider_failure_count,
        "usage": result.usage.to_dict(),
        "is_error": result.is_error,
        "error": _session_error(result.error_details),
        "diagnostics": asdict(result.diagnostics) if result.diagnostics is not None else None,
    })


def _diagnostics(config: AgentLoopConfig, ctx: AgentLoopContext, reason: str) -> LoopDiagnostics:
    return LoopDiagnostics(reason, ctx.provider_attempt_count, ctx.provider_failure_count,
        ctx.tool_request_count, ctx.tool_call_count, ctx.tool_started_count, ctx.tool_error_count,
        ctx.tool_denied_count, ctx.tool_budget_skipped_count, ctx.tool_output_skipped_count,
        config.max_tool_calls_per_turn, ctx.turn_tool_call_count, config.max_turns)


def _append_session_record(
    ctx: AgentLoopContext,
    event: str,
    data: dict[str, Any],
) -> None:
    if ctx.session is None or ctx.session_run_id is None:
        return
    try:
        ctx.session.append(
            "meta",
            {
                "kind": "runRecord",
                "schema_version": 1,
                "run_id": ctx.session_run_id,
                "event": event,
                "data": data,
            },
        )
    except Exception as exc:  # noqa: BLE001 — persistence must not change run semantics
        logger.warning("session run record append failed: %s", exc)


def _session_error(details: dict | None) -> dict[str, Any] | None:
    if not details:
        return None
    result = {}
    for key in ("kind", "error", "model"):
        if key not in details:
            continue
        value = details[key]
        result[key] = (
            _bounded_session_text(value)
            if isinstance(value, str)
            else value
        )
    if 'diagnostics' in details:
        result['diagnostics'] = details['diagnostics']
    return result


def _bounded_session_text(value: str, limit: int = 512) -> str:
    return value if len(value) <= limit else value[:limit] + "…"


def _aborted(signal: asyncio.Event | None) -> bool:
    return signal is not None and signal.is_set()



__all__ = ["run_agent_loop", "AgentLoopContext"]
