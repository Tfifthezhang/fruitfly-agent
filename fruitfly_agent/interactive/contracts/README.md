# Interaction Contracts

[Up: Interactive](../README.md)

Define the data and capabilities shared by hosts, Application, Session, and frontends. This package contains protocols and immutable views; it does not construct Providers, manage resources, or implement algorithms.

`RuntimeFactory.prepare_configuration(session_path=...)` prepares a replacement
from the host's draft for the same conversation. Its handle's activation callback
owns persistence; preparation/startup failure must retain the draft and saved
configuration. `ConfigurationLaunchResult.start` requests that operation in an
active session without frontend saving. `ConfigurationEditResult.saved` reports
an offline edit without launch intent. `StartupSnapshot` and `StartupAction`
separate panel presentation from the host's explicit startup operation.
`RuntimeCleanupError` reports unsuccessful resource retirement and prevents retry.

`ModelSetupService.defaults(option_id, values)` supplies non-secret JSON mappings
for model review, including `service`, `parameters` and `transport`. Hosts use the
same defaults when staging. Frontends display them without vendor dispatch or
request execution; credential values are never included.
The host validates a pending `parameters` JSON field through `defaults()` before
secret input, returning the same parsed mapping later used by `stage()`.
Each `ModelSetupOption` describes one service; `group` supplies its presentation
group metadata. `ModelSetupService.field(option_id, name, values)` supplies
refreshed protocol choices, constant SDK, endpoint/credential defaults and
harness-required capabilities. Frontends select service, then protocol, then fields. Hosts derive
protocols and automatic SDK from their adapter registry; frontends do not enumerate
IDs, map protocols to SDKs or construct SDK clients.

| File | Public entries / responsibility |
|---|---|
| [runtime.py](runtime.py) | RuntimeFactory, RuntimeSession, RuntimeAuthorization, and the RuntimeHandle protocol |
| [startup.py](startup.py) | Offline panel snapshot, launch choices and configuration edit result |
| [inputs.py](inputs.py) | `UserContent`, `ImageAttachment`, bounded input normalization and image-message construction for frontends |
| [commands.py](commands.py) | CommandDescription and help formatting, InteractiveCommand, CommandResult, optional read-only panels, CommandContext and CommandHandler |
| [events.py](events.py), [models.py](models.py) | Event envelopes, EventSink, status, history, and session views |
| [configuration.py](configuration.py), [model_setup.py](model_setup.py) | Configuration choices, optional default-restoration capability, model forms and staging |
| [mechanism_setup.py](mechanism_setup.py) | Optional guided mechanism forms, non-secret credential status and atomic staging |
| [improvement.py](improvement.py) | Workflow metadata, cancellation, activity and optional history and log queries |
| [experience.py](experience.py) | Independent pending-lesson views and explicit commit/reject capability |
| [candidates.py](candidates.py) | Candidate views with evidence assessments, review, and isolated preparation/activation contracts |
| [task_packs.py](task_packs.py) | Task material and correction views/services |

`ComponentImprovementClient` exposes `workflow_configuration()`.
`ImprovementService` also supports cancellation. A preview value carries
information about a prepared request. Neither interface submits a search.
See [Application queries](../application/README.md#inspect-research-capabilities).

Inject candidate preparation and task materials independently. Candidate
preparation returns a handle satisfying this package's runtime protocol.
The concrete [Application handle](../application/README.md) is exported as
`fruitfly_agent.interactive.RuntimeHandle`.

Runtime protocols reference public Core result, context-item, and permission types. Other view contracts remain independent of Core. Contracts do not import any Interactive implementation, including in TYPE_CHECKING blocks. Event and data serialization behavior is independent of directory layout; no schema or project version changes.

`InteractiveStatus.mechanism_details` describes visible active components, including
capability-only tools and execution environments. `InteractiveMechanism.tool_names`
contains declared tool names; the status's `tool_names` identifies installed tools.
The separate `mechanisms` tuple retains the experimental-mechanism ID collection.
Application sets `improvement_available` when its injected service implements the
component-workflow client protocol, without querying or constructing that service.
Availability does not mean an experiment is running.

`InteractiveStatus.working_directory` remains the local host workspace.
Its optional `execution_environment` is an immutable
`InteractiveExecutionEnvironment` from `models.py`, carrying a display label,
execution directory and optional server address. Run supplies this view from the
installed Lab backend; missing metadata is Unavailable. It describes the current
runtime, without credentials, transport objects or live health guarantees.
Existing hosts can omit it. Welcome and `/status` share this status data.

`CommandResult.panel` optionally carries a `CommandPanel` of titled
`CommandSection` values, each containing a category hint and labelled text rows.
The original `text` field remains a complete plain-text fallback. These frozen
views describe text and category hints rather than terminal styling, service
objects or runtime configuration.
Renderers select layout and color without inspecting a command's name.

For Session-backed runtimes, `InteractiveStatus.message_count` and
`RunStarted.message_count` describe committed canonical conversation messages,
independent of the retained model projection. Metadata and compaction entries do
not count. See [Session integration](../session/README.md) for live counting and
the fallback used by hosts without a Session store.

No environment variables, model calls, filesystem writes, or resource ownership. Concrete effects belong to service implementations. See [Run adapters](../../run/adapters/README.md) and [terminal feature extensions](../terminal/features/README.md).

`ToolServiceStartPlan` and `ToolServiceStartupApproval` describe a host decision
before an external tool process starts. Only executable, arguments, local directory
and injected variable names are exposed. `InteractiveStatus.tool_services` contains
generic `ToolServiceStatus` views with observed state, location, transport and tool
names. These are distinct from `execution_environment`; status never probes a
service or grants permission. See [MCP startup](../../lab/mcp/README.md).

Configuration mechanism views carry registration-owned implementation/guide paths and `input_parameters`. Workflow views expose available components, generators, execution strategies, materials, verification modes and effect scopes. Parameter views carry descriptions, choices, nullability and numeric bounds. The research host validates execution requests independently.

```bash
.venv/bin/python -m unittest tests.architecture.test_boundaries tests.contracts.test_public_api tests.contracts.test_signatures -v
.venv/bin/python -m mypy
```

Tool start/finish events carry an optional plain-text `description`. Tool finish
adds `status` (`succeeded`, `failed`, `cancelled`, or `unknown`) and optional
`elapsed_seconds`. These fields are renderer-neutral and additive. Older payloads
without status deserialize as `unknown`; frontends must not infer success from
completion alone. `terminate` requests stopping the loop and is independent of
success/failure. Existing event IDs, sequence ordering and unknown-field handling
remain unchanged.

`WorkflowConfiguration.executions` carries execution labels, compatible component
IDs, material choices, typed parameters and declared defaults. `WorkflowRequest`
adds `execution_id` and `execution_parameters` without changing existing positional
fields. The terminal can select editor comparison without encoding algorithm IDs.
Hosts can omit the new execution views to keep existing custom menus.

`CommandDescription` carries name, summary, usage, discovery visibility and declared
aliases. Discovery views contain no handlers. `format_command_help()` presents
those views without querying a host. Command registration and dispatch remain with
Interaction and Terminal; terminal completion data belongs to I/O.

[maintenance.py](maintenance.py) describes optional idle maintenance and cancellation.
[retained_state.py](retained_state.py) describes document inspection and batch review.
These ports contain no algorithm IDs. Hosts can omit them.

[subagents.py](subagents.py) defines `SubagentMonitor`, `SubagentSnapshot` and
`SubagentStatus`. This optional RuntimeHandle capability provides read-only
revisioned snapshots and execution details. It distinguishes execution state,
cleanup, model identity and unknown measurements; it grants no control authority.

## Observe submission time

`AssistantMessageStarted` identifies a visible model response by request index.
Its elapsed seconds and `RunFinished.elapsed_seconds` use the submission's
monotonic clock, including preparation, tools and approvals, excluding queued
waiting. Missing durations remain unknown. Event serialization retains exact
token integers; compact units are terminal presentation only.

Command descriptions include a presentation-only `help_group`; diagnostics remain
executable and discoverable through detailed help. Operation status exposes a
bounded description and output preview. `OperationService.output` reads a snapshot
without executing, waiting for, cancelling or advancing an operation.

`InteractiveStatus.model_profile` is the active manifest's model alias, independent
of editable configuration. Hosts without an alias leave it empty. Model setup can
project configured limits and connection identity with `describe_model` without
exposing credential values. `CommandPanel.meter` optionally carries a neutral
`CommandMeter` of recorded input, capacity, reserve and estimate provenance; no
color or terminal behavior enters the contract.
