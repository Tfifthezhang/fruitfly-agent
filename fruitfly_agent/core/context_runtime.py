"""Core-owned context projection execution and persistence.

This module is deliberately internal.  It keeps compaction coordination out
of the agent loop while Lab remains responsible only for proposing decisions.
"""

from __future__ import annotations

import asyncio
import logging
import json
from time import monotonic
from copy import deepcopy
from dataclasses import asdict, replace as dataclasses_replace
from .context.validation import valid_tool_links, can_rebase_context
from .data_model.runtime import ProviderView
from typing import Any

from .data_model.context import ContextDecision, ContextItem, ContextSnapshot, ContextTrigger, ContextActivity, ContextActivitySink
from .data_model.messages import (
    AgentMessage,
    AssistantMessage,
    CustomMessage,
    ToolResultMessage,
    UserMessage,
)
from .data_model.runtime import AgentLoopContext
from .errors import FatalError, OverflowError
from .extensions.hooks import BEFORE_COMPACTION, CONTEXT_ACTIVITY, BeforeCompactionEvent, HookRegistry
from .context import ContextReducer

logger = logging.getLogger(__name__)


def initialize_context_items(session: Any, messages: list[AgentMessage]) -> list[ContextItem]:
    """Restore durable canonical items or seed them for a new session."""

    if session is not None and hasattr(session, "context_items"):
        try:
            items = list(session.context_items())
            if items:
                projected = list(session.messages())
                if len(messages) > len(projected) and messages[: len(projected)] == projected:
                    for message in messages[len(projected) :]:
                        entry = session.append("message", {"message": message.to_dict()})
                        items.append(ContextItem(id=f"session:{entry.id}", message=message))
                return items
            persisted: list[ContextItem] = []
            for message in messages:
                entry = session.append("message", {"message": message.to_dict()})
                persisted.append(ContextItem(id=f"session:{entry.id}", message=message))
            return persisted
        except Exception as exc:  # noqa: BLE001 — session failure never kills the run
            logger.warning("session canonical read failed: %s", exc)
    return [
        ContextItem(id=f"input:{index}", message=message)
        for index, message in enumerate(messages)
    ]


def append_message(ctx: AgentLoopContext, message: AgentMessage) -> None:
    """Append one fact to both the active projection and canonical transcript."""

    ctx.revision += 1
    ctx.messages.append(message)
    item_id = f"run:{len(ctx.canonical_items) + 1}"
    if ctx.session is not None:
        try:
            entry = ctx.session.append("message", {"message": message.to_dict()})
            if hasattr(entry, "id"):
                item_id = f"session:{entry.id}"
        except Exception as exc:  # noqa: BLE001 — session write never kills the run
            logger.warning("session append failed: %s", exc)
    ctx.canonical_items.append(ContextItem(id=item_id, message=message))


def snapshot(ctx: AgentLoopContext, trigger: ContextTrigger, *, report: ContextActivitySink | None = None) -> ContextSnapshot:
    """Freeze the current canonical transcript and model projection."""

    return ContextSnapshot(
        canonical_items=tuple(ctx.canonical_items),
        messages=tuple(ctx.messages),
        system_prompt=ctx.system_prompt,
        tools=tuple(ctx.tools),
        context_window=ctx.context_window,
        context_budget=ctx.context_budget,
        model=ctx.model,
        max_tokens=ctx.max_tokens,
        trigger=trigger,
        last_input_tokens=ctx.last_input_tokens,
        overflow_attempt=ctx.overflow_attempt,
        signal=ctx.signal,
        measurement=ctx.measurement,
        context_state=deepcopy(ctx.context_state),
        revision=ctx.revision,
        rebase_allowed=can_rebase_context(ctx.provider, ctx.messages, []),
        report_activity=report,
    )


async def check_budget(
    ctx: AgentLoopContext,
    hooks: HookRegistry,
    reducer: ContextReducer | None,
) -> None:
    """Ask Lab for a pre-request decision and commit it when valid."""

    if reducer is None or ctx.overflow_attempt > 0:
        return
    for _ in range(ctx.max_context_recovery_attempts):
        current = snapshot(ctx, "budget", report=_activity_reporter(ctx, hooks))
        decision = await _call_reducer(reducer.check_budget, current,
            label="reducer.check_budget", default=None)
        if not isinstance(decision, ContextDecision):
            return
        if decision.messages is None and decision.state == current.context_state.get(decision.mechanism_id):
            return
        if not await _commit_decision(ctx, hooks, current, decision):
            return
        await measure_context(ctx)
        if ctx.measurement is None or ctx.context_budget.fits(ctx.context_window, ctx.measurement):
            return


def is_context_overflow(
    error: Exception,
    ctx: AgentLoopContext,
    reducer: ContextReducer | None,
) -> bool:
    """Recognize explicit overflow and guarded unknown-400 overflow."""

    if isinstance(error, OverflowError):
        return True
    return bool(
        isinstance(error, FatalError)
        and error.details
        and error.details.get("unknown_400")
        and reducer is not None
        and _safe_estimate(reducer, ctx) > ctx.context_window
    )


async def recover_from_overflow(
    error: Exception,
    ctx: AgentLoopContext,
    hooks: HookRegistry,
    reducer: ContextReducer | None,
) -> dict[str, Any] | None:
    """Commit a recovery decision; ``None`` means retry the request."""

    if reducer is None:
        return _overflow_details(ctx, str(error))
    if ctx.overflow_attempt >= ctx.max_context_recovery_attempts:
        return _overflow_details(ctx, str(error), recovery="attempt_limit")
    ctx.overflow_attempt += 1
    current = snapshot(ctx, "overflow", report=_activity_reporter(ctx, hooks))
    decision = await _call_reducer(
        reducer.react_to_overflow,
        current,
        error,
        label="reducer.react_to_overflow",
        default=None,
    )
    if decision is None:
        return _overflow_details(ctx, str(error), recovery="unavailable")
    if not isinstance(decision, ContextDecision):
        return _invalid_decision(ctx, decision)
    committed = await _commit_decision(ctx, hooks, current, decision)
    if decision.retry and committed:
        return None
    if committed and decision.messages is None and decision.state is not None:
        return _overflow_details(ctx, str(error), recovery="state_only_progress")
    return _invalid_decision(ctx, decision)


def _safe_estimate(reducer: ContextReducer, ctx: AgentLoopContext) -> int:
    try:
        return reducer.estimate(snapshot(ctx, "overflow"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("reducer.estimate failed (isolated): %s", exc)
        return ctx.context_window + 1


async def _commit_decision(
    ctx: AgentLoopContext,
    hooks: HookRegistry,
    current: ContextSnapshot,
    decision: Any,
) -> bool:
    if not isinstance(decision, ContextDecision):
        return False
    if current.revision != ctx.revision:
        return False
    if decision.base_revision is not None and decision.base_revision != ctx.revision:
        return False
    if decision.messages is None and decision.state is None:
        return False
    message_types = (UserMessage, AssistantMessage, ToolResultMessage, CustomMessage)
    metadata = deepcopy(decision.metadata)
    if not isinstance(metadata, dict):
        return False
    state = deepcopy(decision.state)
    if state is not None:
        if not isinstance(state, dict) or not decision.mechanism_id:
            return False
        try:
            if len(json.dumps(state, allow_nan=False).encode()) > 128000:
                return False
        except (TypeError, ValueError):
            return False
    projection = None
    started = monotonic()

    async def publish_outcome(outcome):
        await hooks.emit(BEFORE_COMPACTION, dataclasses_replace(
            event, outcome=outcome, commit_elapsed_seconds=monotonic() - started))

    if decision.messages is not None:
        if not isinstance(decision.messages, tuple) or any(not isinstance(m, message_types) for m in decision.messages):
            return False
        event = BeforeCompactionEvent(messages=list(decision.messages),
            estimated_tokens=decision.estimated_tokens_before or 0, trigger=current.trigger,
            mechanism_id=decision.mechanism_id, metadata=metadata)
        event = await hooks.run(BEFORE_COMPACTION, event)
        if (event.cancel or not isinstance(event.messages, list)
                or any(not isinstance(m, message_types) for m in event.messages)
                or not isinstance(event.metadata, dict)):
            await publish_outcome("cancelled" if event.cancel else "rejected")
            return False
        projection = list(event.messages)
        if not valid_tool_links(projection) or not can_rebase_context(ctx.provider, ctx.messages, projection):
            await publish_outcome("rejected")
            return False
        if ctx.context_meter is not None:
            measurement = await ctx.context_meter.measure(ProviderView(ctx.system_prompt, projection,
                ctx.tools, ctx.model, ctx.max_tokens), ctx.provider, signal=ctx.signal)
            if not measurement.fits(ctx.context_window):
                await publish_outcome("rejected")
                return False
        if ctx.signal is not None and ctx.signal.is_set():
            await publish_outcome("cancelled")
            raise asyncio.CancelledError
        if current.revision != ctx.revision or decision.base_revision is not None and decision.base_revision != ctx.revision:
            await publish_outcome("rejected")
            return False
        payload = {'messages': [m.to_dict() for m in projection],
            'tokensBefore': event.estimated_tokens, 'mechanismId': decision.mechanism_id,
            'trigger': current.trigger, 'metadata': event.metadata}
        if state is not None:
            payload['state'] = state
        entry_type = 'compaction'
    else:
        payload = {'kind': 'context_state', 'mechanismId': decision.mechanism_id, 'state': state}
        entry_type = 'meta'
    if ctx.signal is not None and ctx.signal.is_set():
        if projection is not None:
            await publish_outcome("cancelled")
        raise asyncio.CancelledError
    if ctx.session is not None:
        try:
            ctx.session.append(entry_type, payload, sync=True)
        except Exception as exc:
            # Do not append diagnostics to an uncertain writer with an unconfirmed next ID.
            ctx.session = None
            if projection is not None:
                await publish_outcome("failed")
            raise FatalError('context checkpoint persistence failed; reopen the Session before continuing',
                details={'kind': 'context_commit_unconfirmed', 'error_type': type(exc).__name__}) from exc
    if state is not None:
        ctx.context_state[decision.mechanism_id] = state
        ctx.revision += 1
    if projection is not None:
        ctx.messages[:] = projection
        ctx.revision += 1
        await publish_outcome("applied")
    return True


def restore_context_state(session: Any) -> dict[str, Any]:
    if session is None:
        return {}
    state = {}
    for entry in session.read_all():
        payload = entry.payload
        if entry.type == 'compaction' or entry.type == 'meta' and payload.get('kind') == 'context_state':
            if 'state' in payload:
                if not isinstance(payload['state'], dict) or not isinstance(payload.get('mechanismId'), str):
                    raise ValueError('invalid persisted context state')
                state[payload['mechanismId']] = deepcopy(payload['state'])
    return state


async def measure_context(ctx: AgentLoopContext) -> None:
    if ctx.context_meter is not None:
        ctx.measurement = await ctx.context_meter.measure(ProviderView(ctx.system_prompt, list(ctx.messages),
            list(ctx.tools), ctx.model, ctx.max_tokens), ctx.provider, signal=ctx.signal)


async def _call_reducer(fn: Any, *args: Any, label: str, default: Any) -> Any:
    try:
        result = fn(*args)
        if hasattr(result, "__await__"):
            result = await result
        return result
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, FatalError) and isinstance(exc.details, dict) and exc.details.get('kind') in {'model_budget_exhausted', 'unconfirmed_cancellation'}:
            raise
        logger.warning("%s failed (isolated): %s", label, exc)
        return default


def _activity_reporter(ctx: AgentLoopContext, hooks: HookRegistry) -> ContextActivitySink:
    async def report(event: ContextActivity) -> None:
        from dataclasses import asdict
        import re
        import math
        if (not isinstance(event, ContextActivity)
                or any(not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', v)
                       for v in (event.mechanism_id, event.stage, event.outcome))
                or not isinstance(event.reason, str) or event.reason and not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', event.reason)
                or isinstance(event.elapsed_seconds, bool) or not isinstance(event.elapsed_seconds, (int, float))
                or not math.isfinite(event.elapsed_seconds) or event.elapsed_seconds < 0
                or any(type(v) is not int or v < 0 for v in (event.input_tokens, event.output_tokens))):
            return
        if ctx.session is not None and ctx.session_run_id is not None:
            try:
                ctx.session.append('meta', {'kind': 'runRecord', 'schema_version': 1,
                    'run_id': ctx.session_run_id, 'event': 'context_activity', 'data': asdict(event)})
            except Exception:
                logger.warning('context activity persistence failed')
        await hooks.emit(CONTEXT_ACTIVITY, event)
    return report


def _overflow_details(
    ctx: AgentLoopContext, error: str, *, recovery: str | None = None
) -> dict[str, Any]:
    details = {
        "kind": "context_overflow",
        "error": error,
        "model": ctx.model,
        "context_window": ctx.context_window,
        "messages": len(ctx.messages),
        "overflow_attempts": ctx.overflow_attempt,
    }
    if ctx.measurement is not None:
        details["measurement"] = asdict(ctx.measurement)
        details["effective_input_capacity"] = ctx.context_budget.capacity(
            ctx.context_window, ctx.measurement.output_reserve)
    if recovery is not None:
        details["recovery"] = recovery
    return details


def _invalid_decision(ctx: AgentLoopContext, decision: Any) -> dict[str, Any]:
    return _overflow_details(ctx, f"invalid reducer decision: {type(decision).__name__}")
