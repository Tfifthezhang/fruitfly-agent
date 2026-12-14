# Core

[Up: Runtime Architecture](../README.md)

Core runs the Agent loop and defines the contracts used by the surrounding modules. It does not import Providers, Lab, Interactive, or Eval.

## Run a task

Configure `AgentLoopConfig` with a Provider, tools, execution environment, context pipeline, and optional Session, then call `run_agent_loop`. The [offline example](../../examples/extensions/README.md) shows these capabilities through the Application.

| Area | Entry point | Responsibility |
|---|---|---|
| Loop | [loop.py](loop.py), [config.py](config.py) | `run_agent_loop`, configuration, callbacks, and termination |
| Messages and views | [Data model](data_model/README.md) | Shared runtime data |
| Components and hooks | [Extensions](extensions/README.md) | Provider, Session, and lifecycle contracts |
| Tool dispatch | [Tool runtime](tool_runtime/README.md) | Argument validation and execution |
| Execution backend | [Environment](env/README.md) | Filesystem and shell protocols |
| Model context | [Context](context/README.md) | Stage execution, reduction, and overflow recovery |
| Persistence | [Session](session/README.md) | Append-only conversation storage |
| Model stream | [model_stream.py](model_stream.py) | Stream events and terminal states |
| Mechanisms | [mechanisms.py](mechanisms.py) | Generic mechanism descriptions |

## Runtime rules

| Case | Behavior |
|---|---|
| Tool failure | Lookup, argument, blocking, and ordinary execution failures become error `ToolResultMessage` entries. |
| Declared tool error | `AgentToolResult.error(...)` preserves `is_error` in the message and diagnostic counters. |
| Tool result observation | Optional `on_tool_result` receives isolated batch-result snapshots, including failures and cancellation; see [Tool runtime](tool_runtime/README.md#observe-tool-calls). |
| Callback failure | Use the default defined at the call site; propagate task cancellation. |
| Environment failure | Operations return `Result`; `unwrap()` raises on a failed result. |
| Provider failure | Adapters may retry transient errors within configured limits; Core routes overflow to recovery and other failures to a terminal result. |
| Output token limit | Skip all tool calls in the truncated response and record associated error results. Three consecutive truncated responses end with an `output_limit` error; a complete response resets the counter. |
| Non-final response | `AssistantMessage.continue_turn` requests another model response. Consecutive non-final responses without tools are separately bounded by `max_turns`; the limit returns `continuation_limit`. |
| Final response | A complete response without tool calls or `continue_turn` ends the inner loop. Injected follow-up messages may start another bounded turn. Normal completion does not establish task correctness. |
| Tool budget | `max_tool_calls_per_turn` limits attempts within one outer turn. Execute only the remaining batch allowance; skipped calls each receive an associated error result. Follow-up turns receive a fresh allowance. |
| Turn budget | `max_turns` bounds outer turns, including follow-ups; it is not a Provider request or monetary limit. |
| Tool termination | Finish only when every result in the batch requests termination. Exclusive tools reject mixed batches before effects. |
| Cancellation | Discard an uncommitted response when cancellation arrives during streaming. Propagate task cancellation after recording an aborted snapshot and notifying passive end observers. Preserve completed tool outcomes and pair unresolved calls with interrupted/unknown results; effects are not rolled back or automatically replayed. |
| Context change | Validate and persist a decision before committing the model projection. |
| Canonical conversation | Preserve valid conversation facts rather than replacing them with summaries. |
| Provider overflow | Use bounded recovery; return a structured overflow failure if recovery cannot proceed. |
| Streaming failure | Return an error terminal state rather than an assistant message; close suspended stream producers. |

Concrete algorithms belong in Lab. Extend Core only when an existing public protocol cannot express a general runtime requirement. Core has no module-specific environment variables.

`AgentLoopResult.diagnostics` supplies immutable `LoopDiagnostics`, also persisted
in the Session's terminal run record. It distinguishes the termination cause,
Provider attempts/failures, requested/attempted/started tools, errors, denials and
budget/output skips. Attempts include rejected calls; started counts tool bodies.
The last-turn allowance is separate from whole-execution counters. A tool-budget
stop keeps its established result status while reporting `tool_budget_exhausted`;
it is not evidence of task success. Older results may have no diagnostics.

## Verify

```bash
.venv/bin/python -m unittest discover -s tests/core -t . -v
```

`REQUEST_PREPARED` observes the final request projection after context transformations and budgeting. Estimates use the selected reducer; no estimator means unknown. Core records request statistics and Provider activity without storing complete request bodies. See [Session records](session/README.md) and [Provider waiting policy](../providers/PROVIDER_GUIDE.md#bound-waiting-and-retries).

`StreamActivity` can also report a server-owned tool's name, ID and state. These
facts remain Provider activity; Core never dispatches those tools locally or
charges them to its host-tool counter. Actual billing remains service-specific.

The loop keeps turn/tool budgets and termination decisions in one control flow. Request preparation commits hook changes, applies context stages, checks the reduction budget, and records the final projection before calling the Provider. Response recording persists the hook-adjusted assistant and receipt, updates cumulative usage, and then notifies observers. Cancellation after budgeting or request observation prevents the next Provider call.

`AgentLoopConfig.tool_authorizer` is an execution-scoped generic authorization seam. It runs after final tool argument validation and does not use ordinary fail-open Hook callbacks. See [Tool authorization](tool_runtime/README.md#authorize-final-calls). Direct Core callers without an authorizer remain unrestricted; standard Run installs a policy.

## Observe operation failures and time

[Observation](observation/README.md) defines passive, correlated operation facts.
The loop persists them separately from canonical messages and concise run records.
Context stages, authorization wait, execution and Provider work retain separate
intervals. Consumers must distinguish overlapping stage totals, interval-union wall
time and unfinished operations. Observation is not execution or retry policy.

`ParameterDescriptor` supports structured `object` parameters with finite
JSON-shaped values and string keys. Defaults and validated values are copied.
Owners retain schema validation and authorization; generic menus and persistence
consume the same declaration.

## Read shared configuration data

[configuration_resources.py](configuration_resources.py) owns one strict YAML
decoder and bounded installed-resource reads. It rejects duplicate/non-string map
keys, returns detached values, and accepts only explicit package/resource names
chosen by code. It contains no owner schemas, algorithm defaults or execution policy.
Runtime specification owns file references and source receipts; owners validate
parameter types and authority. PyYAML supplies decoding through this shared helper.
Offline checks: `tests.core.test_configuration_resources`.

## Enforce working input capacity

Every main request must fit both the actual model window and the independent
[working context budget](../lab/context_manager/budget/README.md). Core sends that
budget to all reducers, remeasures after transformations and reduction hooks, and
blocks unknown or oversized working input before a Provider call. Direct callers
must inject `ContextMeter`; Lab assembly and role runners provide it automatically.
`context_budget_exhausted` retains prior usage and completed tool counters and is
not reported as model completion. Model-capacity overflow keeps its separate
bounded recovery behavior.
