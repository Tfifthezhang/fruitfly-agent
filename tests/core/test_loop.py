"""Loop invariants — G1..G5 gates (faux provider, zero network)."""

import asyncio
from dataclasses import replace
import unittest

from fruitfly_agent.core.data_model.runtime import BeforeToolCallResult
from fruitfly_agent.core.extensions.protocols import PrepareNextTurnResult
from fruitfly_agent.core.data_model import (
    AssistantMessage,
    TextBlock,
    ToolCallBlock,
    ToolResultMessage,
    Usage,
    UserMessage,
)
from fruitfly_agent.core.extensions.hooks import (
    REQUEST_PREPARED,
    BEFORE_REQUEST,
    BEFORE_TOOL,
    HookRegistry,
    ToolEvent,
)
from fruitfly_agent.core.loop import run_agent_loop
from fruitfly_agent.core.model_stream import StreamDone, StreamError, TextDelta

from tests.support.faux_provider import FauxProvider
from tests.support.loop import make_config, make_tool, run_loop


class TestLoop(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.provider = FauxProvider()

    async def test_simple_text_turn(self):
        self.provider.respond_text("hello there")
        config = make_config(self.provider)
        result = await run_loop(config, "say hi")
        self.assertFalse(result.is_error, result.error_details)
        self.assertEqual(result.stop_reason, "stop")
        self.assertEqual(result.messages[-1].text, "hello there")
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(result.diagnostics.termination_reason, "model_complete")

    # --- G1: length-truncated tool calls are NEVER executed -----------------

    async def test_tool_batch_cannot_exceed_remaining_budget(self):
        for mode in ("parallel", "sequential"):
            with self.subTest(mode=mode):
                provider = FauxProvider()
                tool, calls = make_tool(execution_mode=mode)
                provider.respond_tool_call("count", {"value": "first"})
                provider.respond(AssistantMessage(content=[
                    ToolCallBlock(id=f"batch_{i}", name="count", input={"value": str(i)})
                    for i in range(3)
                ], stop_reason="toolUse"))
                result = await run_loop(make_config(
                    provider, [tool], max_tool_calls_per_turn=2,
                ), "work")
                self.assertEqual([{"value": "first"}, {"value": "0"}], calls)
                self.assertEqual(2, result.tool_call_count)
                errors = [m for m in result.messages if isinstance(m, ToolResultMessage) and m.is_error]
                self.assertEqual(["batch_1", "batch_2"], [m.tool_call_id for m in errors])
                self.assertTrue(all("not executed" in m.text for m in errors))
                self.assertEqual(2, len(provider.calls))

    async def test_zero_tool_budget_preserves_each_call_association(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": "unused"})
        result = await run_loop(make_config(
            self.provider, [tool], max_tool_calls_per_turn=0,
        ), "work")
        self.assertEqual([], calls)
        self.assertEqual(0, result.tool_call_count)
        self.assertEqual("call_1", result.messages[-1].tool_call_id)
        self.assertTrue(result.messages[-1].is_error)

    async def test_tool_budget_resets_for_follow_up_turn(self):
        tool, calls = make_tool()
        for value in ("first", "second"):
            self.provider.respond_tool_call("count", {"value": value})
            self.provider.respond_text("done")
        follow_ups = [[UserMessage(content="continue")], []]
        result = await run_loop(make_config(
            self.provider, [tool], max_tool_calls_per_turn=1,
            get_follow_up_messages=lambda ctx: follow_ups.pop(0),
        ), "work")
        self.assertEqual(2, len(calls))
        self.assertEqual(2, result.tool_call_count)
        self.assertEqual(2, result.turn_count)

    async def test_consecutive_truncation_is_bounded_with_and_without_tools(self):
        for with_tools in (False, True):
            with self.subTest(with_tools=with_tools):
                provider = FauxProvider()
                tool, calls = make_tool()
                for _ in range(5):
                    if with_tools:
                        provider.respond_length_with_tool_call("count", {"value": "unused"})
                    else:
                        provider.respond_text("partial", stop_reason="length")
                result = await run_loop(make_config(provider, [tool], max_turns=1), "work")
                self.assertTrue(result.is_error)
                self.assertEqual("output_limit", result.error_details["kind"])
                self.assertEqual(3, result.error_details["attempts"])
                self.assertEqual(3, len(provider.calls))
                self.assertEqual([], calls)

    async def test_complete_response_resets_truncation_counter(self):
        tool, calls = make_tool()
        for _ in range(2):
            self.provider.respond_text("partial", stop_reason="length")
        self.provider.respond_tool_call("count", {"value": "complete"})
        for _ in range(2):
            self.provider.respond_text("partial", stop_reason="length")
        self.provider.respond_text("done")
        result = await run_loop(make_config(self.provider, [tool]), "work")
        self.assertFalse(result.is_error)
        self.assertEqual(6, len(self.provider.calls))
        self.assertEqual(1, len(calls))

    async def test_length_truncated_tool_calls_not_executed(self):
        tool, calls = make_tool()
        self.provider.respond_length_with_tool_call("count", {"value": "x"})
        self.provider.respond_text("retried and done")
        config = make_config(self.provider, [tool])
        result = await run_loop(config, "do it")
        self.assertFalse(result.is_error)
        self.assertEqual(calls, [])  # the tool was never executed
        # An error tool result told the model its call was truncated.
        errors = [
            m
            for m in result.messages
            if isinstance(m, ToolResultMessage) and m.is_error
        ]
        self.assertEqual(len(errors), 1)
        self.assertIn("NOT executed", errors[0].text)

    # --- G2: terminate semantics -------------------------------------------

    async def test_partial_terminate_continues(self):
        tool, calls = make_tool()
        terminator, calls2 = make_tool("terminator", terminate=True)
        self.provider.respond_tool_call("count", {"value": "a"})
        self.provider.respond_tool_call("count", {"value": "b"})
        self.provider.respond_tool_call("terminator", {"value": "c"})
        config = make_config(self.provider, [tool, terminator])
        result = await run_loop(config, "work")
        self.assertFalse(result.is_error)
        # First batches had count only (no terminate) → loop continued.
        # Terminator batch: every result terminate=True → run ended.
        self.assertEqual(result.stop_reason, "stop")
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(calls2), 1)

    async def test_all_terminate_stops(self):
        tool, calls = make_tool("terminator", terminate=True)
        self.provider.respond_tool_call("terminator", {"value": "x"})
        self.provider.respond_text("should never be requested")
        config = make_config(self.provider, [tool])
        result = await run_loop(config, "stop now")
        self.assertFalse(result.is_error)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(self.provider.calls), 1)  # second response never consumed
        self.assertEqual(result.diagnostics.termination_reason, "tool_terminated")
        self.assertIsInstance(result.messages[-1], ToolResultMessage)

    async def test_exclusive_tool_rejects_mixed_batch_before_effects_and_can_retry(self):
        tool, calls = make_tool()
        terminator, finishes = make_tool("finish", terminate=True)
        terminator = replace(terminator, requires_exclusive_batch=True)
        observed = []
        self.provider.respond(AssistantMessage(content=[
            ToolCallBlock("finish-mixed", "finish", {"value": "premature"}),
            ToolCallBlock("write-mixed", "count", {"value": "must not execute"}),
        ], stop_reason="toolUse"))
        self.provider.respond_tool_call("finish", {"value": "ready"})
        self.provider.respond_text("must not be requested")
        result = await run_loop(make_config(self.provider, [tool, terminator],
            on_tool_result=lambda name, result, cancelled: observed.append((name, result.is_error))), "work")

        self.assertFalse(result.is_error, result.error_details)
        self.assertEqual(calls, [])
        self.assertEqual(finishes, [{"value": "ready"}])
        self.assertEqual(observed, [("finish", True), ("count", True), ("finish", False)])
        errors = [m for m in result.messages if isinstance(m, ToolResultMessage) and m.is_error]
        self.assertEqual([m.tool_call_id for m in errors], ["finish-mixed", "write-mixed"])
        self.assertTrue(all("no calls were executed" in m.text for m in errors))
        self.assertEqual(len(self.provider.calls), 2)
        self.assertEqual(result.diagnostics.termination_reason, "tool_terminated")

    # --- G3: nothing can kill the loop --------------------------------------

    async def test_unknown_tool_error_result(self):
        self.provider.respond_tool_call("ghost", {"value": "x"})
        self.provider.respond_text("done")
        config = make_config(self.provider, [])
        result = await run_loop(config, "call ghost")
        self.assertFalse(result.is_error)
        errors = [
            m for m in result.messages if isinstance(m, ToolResultMessage) and m.is_error
        ]
        self.assertEqual(len(errors), 1)
        self.assertIn("not found", errors[0].text)

    async def test_schema_failure_error_result(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": 42})  # coerced ok
        self.provider.respond_tool_call("count", {"bogus": 1})  # missing required
        self.provider.respond_text("done")
        config = make_config(self.provider, [tool])
        result = await run_loop(config, "call count")
        self.assertFalse(result.is_error)
        errors = [
            m for m in result.messages if isinstance(m, ToolResultMessage) and m.is_error
        ]
        self.assertEqual(len(errors), 1)
        self.assertIn("missing required argument", errors[0].text)
        self.assertEqual(len(calls), 1)

    async def test_tool_exception_error_result(self):
        async def boom(ctx):
            raise RuntimeError("kaboom")

        tool = make_tool("count")[0]
        from dataclasses import replace

        tool = replace(tool, execute=boom)
        self.provider.respond_tool_call("count", {"value": "x"})
        self.provider.respond_text("recovered")
        config = make_config(self.provider, [tool])
        result = await run_loop(config, "do it")
        self.assertFalse(result.is_error)
        errors = [
            m for m in result.messages if isinstance(m, ToolResultMessage) and m.is_error
        ]
        self.assertEqual(len(errors), 1)
        self.assertIn("kaboom", errors[0].text)

    async def test_blocked_tool_becomes_error_result(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": "x"})
        self.provider.respond_text("ok")

        def block(ctx):
            return BeforeToolCallResult(block=True, reason="not allowed")

        config = make_config(self.provider, [tool], before_tool_call=block)
        result = await run_loop(config, "do it")
        self.assertFalse(result.is_error)
        self.assertEqual(calls, [])  # never executed
        errors = [
            m for m in result.messages if isinstance(m, ToolResultMessage) and m.is_error
        ]
        self.assertEqual(len(errors), 1)
        self.assertIn("not allowed", errors[0].text)

    async def test_hook_exception_run_survives(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": "x"})
        self.provider.respond_text("done")

        def bad_hook(event: ToolEvent) -> None:
            raise RuntimeError("hook blew up")

        hooks = HookRegistry()
        hooks.add(BEFORE_TOOL, bad_hook)
        config = make_config(self.provider, [tool], hooks=hooks)
        result = await run_loop(config, "do it")
        self.assertFalse(result.is_error)
        self.assertEqual(len(calls), 1)  # tool still executed after hook failure

    async def test_before_tool_hook_rewrites_args_and_exposes_call_id(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": "original"})
        self.provider.respond_text("done")
        hooks = HookRegistry()
        observed_ids: list[str] = []

        def rewrite(event):
            event.args["value"] = "rewritten"

        def observe(event):
            observed_ids.append(event.tool_call_id)

        hooks.add(BEFORE_TOOL, rewrite)
        hooks.on(BEFORE_TOOL, observe)
        result = await run_loop(make_config(self.provider, [tool], hooks=hooks), "go")

        self.assertFalse(result.is_error)
        self.assertEqual([{"value": "rewritten"}], calls)
        self.assertEqual(["call_1"], observed_ids)

    async def test_before_request_commits_before_budget_check(self):
        self.provider.respond_text("done")
        hooks = HookRegistry()

        def prepare(event):
            event.system_prompt = "expanded prompt"
            event.model = "hook-model"
            event.max_tokens = 123

        class RecordingCompactor:
            def __init__(self):
                self.seen = None

            def estimate(self, ctx):
                return 0

            async def check_budget(self, ctx):
                self.seen = (ctx.system_prompt, ctx.model, ctx.max_tokens)
                return None

            async def react_to_overflow(self, ctx, error):
                return None

        hooks.add(BEFORE_REQUEST, prepare)
        compactor = RecordingCompactor()
        config = make_config(self.provider, hooks=hooks)

        result = await run_agent_loop(
            config, [UserMessage(content="go")], context_pipeline=compactor
        )

        self.assertFalse(result.is_error)
        self.assertEqual(("expanded prompt", "hook-model", 123), compactor.seen)
        self.assertEqual("hook-model", self.provider.calls[0]["model"])
        self.assertEqual(123, self.provider.calls[0]["max_tokens"])
        self.assertEqual("hook-model", result.model)

    async def test_abort_during_request_preparation_stops_at_the_correct_boundary(self):
        for cancel_at in ("budget", "observation"):
            with self.subTest(cancel_at=cancel_at):
                provider = FauxProvider()
                provider.respond_text("unused")
                signal = asyncio.Event()
                observed = []
                hooks = HookRegistry()

                class Reducer:
                    def estimate(self, ctx):
                        return 7

                    async def check_budget(self, ctx):
                        if cancel_at == "budget":
                            signal.set()
                        return None

                    async def react_to_overflow(self, ctx, error):
                        return None

                def observe(event):
                    observed.append(event.estimated_tokens)
                    signal.set()

                hooks.on(REQUEST_PREPARED, observe)
                result = await run_agent_loop(make_config(provider, hooks=hooks),
                    [UserMessage(content="go")], signal=signal, context_pipeline=Reducer())
                self.assertEqual("aborted", result.stop_reason)
                self.assertEqual([], provider.calls)
                self.assertEqual([] if cancel_at == "budget" else [13], observed)

    # --- G4: prepareNextTurn / steering / abort ------------------------------

    async def test_prepare_next_turn_swaps_model(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": "a"})
        self.provider.respond_text("second")

        def swap(ctx):
            return PrepareNextTurnResult(model="swapped-model")

        config = make_config(self.provider, [tool], prepare_next_turn=swap)
        result = await run_loop(config, "two turns")
        self.assertFalse(result.is_error)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.provider.calls[1]["model"], "swapped-model")

    async def test_steering_injected_between_turns(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": "a"})
        self.provider.respond_text("done")
        steering: list = []

        def get_steering(ctx):
            drained = list(steering)
            steering.clear()
            return drained

        def add_steering(ctx):
            # Deterministic injection point: prepare_next_turn runs between turns,
            # right before the steering poll of the next iteration.
            steering.append(UserMessage(content="mid-run instruction"))
            return None

        config = make_config(
            self.provider,
            [tool],
            get_steering_messages=get_steering,
            prepare_next_turn=add_steering,
        )
        result = await run_loop(config, "work")
        self.assertFalse(result.is_error)
        self.assertEqual(len(calls), 1)
        # The steering message reached the model: the second call's messages include it.
        second = self.provider.calls[1]
        self.assertTrue(
            any(
                isinstance(m, UserMessage) and m.content == "mid-run instruction"
                for m in second["messages"]
            )
        )

    async def test_abort_returns_aborted(self):
        tool, calls = make_tool()
        self.provider.respond_tool_call("count", {"value": "a"})
        self.provider.respond_text("should never be requested")
        signal = asyncio.Event()

        def abort_between_turns(ctx):
            # Deterministic: runs after the first tool batch, before request 2.
            signal.set()
            return None

        config = make_config(self.provider, [tool], prepare_next_turn=abort_between_turns)
        result = await run_loop(config, "work", signal=signal)
        self.assertEqual(result.stop_reason, "aborted")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(self.provider.calls), 1)  # second request never sent

    # --- G5: garbage streams never raise -------------------------------------

    async def test_garbage_stream_structured_return(self):
        def garbage(ctx, *, signal=None):
            async def broken_gen():
                yield TextDelta(text="partial")
                raise ValueError("stream imploded")

            from fruitfly_agent.core.model_stream import AssistantMessageEventStream

            return AssistantMessageEventStream(broken_gen())

        from dataclasses import replace

        config = replace(make_config(self.provider), provider=garbage)
        result = await run_loop(config, "anything")
        self.assertTrue(result.is_error)
        self.assertIn("stream imploded", result.error_details["error"])

    async def test_script_exhausted_structured_return(self):
        config = make_config(self.provider, [])
        result = await run_loop(config, "anything")  # no scripted responses
        self.assertTrue(result.is_error)
        self.assertIn("script exhausted", result.error_details["error"])


    async def test_partial_delivery_retryable_error_retries_without_duplicate_tools(self):
        from dataclasses import replace
        from fruitfly_agent.core.errors import RetryableError
        from fruitfly_agent.core.model_stream import AssistantMessageEventStream, ThinkingDelta, StreamDone
        from fruitfly_agent.core.data_model import AssistantMessage, TextBlock

        calls = 0

        def flaky(ctx, *, signal=None):
            nonlocal calls
            calls += 1
            attempt = calls

            async def gen():
                if attempt == 1:
                    yield ThinkingDelta(thinking="hmm")
                    raise RetryableError(
                        "stream dropped",
                        details={
                            "failure": {
                                "origin": "provider",
                                "stage": "stream",
                                "code": "response_protocol",
                                "evidence_kind": "exception_type",
                                "retry_disposition": "partial_delivery",
                                "effect_state": "unknown",
                                "exception_type": "RemoteProtocolError",
                                "causes": [],
                                "http_status": None,
                            },
                            "diagnostics": {"attempts": [{"content_delivered": True}]},
                        },
                    )
                yield StreamDone(AssistantMessage(content=[TextBlock(text="recovered")], stop_reason="stop"))

            return AssistantMessageEventStream(gen())

        config = replace(make_config(self.provider), provider=flaky)
        result = await run_loop(config, "hi")
        self.assertFalse(result.is_error)
        self.assertEqual(calls, 2)
        self.assertEqual(result.messages[-1].content[0].text, "recovered")

    async def test_partial_delivery_retry_exhausts_after_cap(self):
        from dataclasses import replace
        from fruitfly_agent.core.errors import RetryableError
        from fruitfly_agent.core.model_stream import AssistantMessageEventStream, ThinkingDelta

        calls = 0

        def always_drops(ctx, *, signal=None):
            nonlocal calls
            calls += 1

            async def gen():
                yield ThinkingDelta(thinking="hmm")
                raise RetryableError(
                    "stream dropped",
                    details={"failure": {"origin": "provider", "stage": "stream", "code": "response_protocol",
                                         "evidence_kind": "exception_type", "retry_disposition": "partial_delivery",
                                         "effect_state": "unknown", "exception_type": "RemoteProtocolError",
                                         "causes": [], "http_status": None}},
                )

            return AssistantMessageEventStream(gen())

        config = replace(make_config(self.provider), provider=always_drops)
        result = await run_loop(config, "hi")
        self.assertTrue(result.is_error)
        self.assertEqual(calls, 3)  # 1 initial + 2 retries

if __name__ == "__main__":
    unittest.main()
