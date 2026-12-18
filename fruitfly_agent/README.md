# Runtime Architecture

[Up: FruitFlyAgent](../README.md) · [Configuration](../CONFIGURATION.md) · [Boundary tests](../tests/architecture/README.md)

Start with [a request](#follow-a-request) to trace an interaction. Use the
module table to choose where a change belongs. The dependency column describes
allowed directions. The optional Eval package can be removed from daily use.

## Modules

| Module | Owns | Depends on |
|---|---|---|
| [Runtime specification](runtime_spec/README.md) | Serializable harness profiles and execution parameters | Core and basic serialization only |
| [Core](core/README.md) | Messages, loop, tools, context contracts, and Session persistence | Core only |
| [Network](network/README.md) | Outbound model route configuration | Network and Core configuration decoding |
| [Providers](providers/README.md) | Model API requests, streaming, and error mapping | Core, Network and Providers |
| [Interactive](interactive/README.md) | Application lifecycle, multi-turn state, events, and terminal | Core and Interactive |
| [Improvement](improvement/README.md) | Reliable stage execution, independent stage times, receipts and stopping through injected ports | Core and Improvement |
| [RSI runtime](rsi/README.md) | Reliable generation transitions and activation reconciliation through injected hosts | Core, Improvement and RSI |
| [Developer Extensions](extensions/README.md) | Developer registration over public owning contracts | Core, Improvement, Lab and Interactive |
| [Lab](lab/README.md) | Tools, environments, context strategies, improvement implementations, and RSI experiment defaults | Core, Network, Runtime specification, Improvement and Lab |
| [Run](run/README.md) | Configuration, Provider construction, assembly, and CLI | All runtime layers |
| [Eval](../fruitfly_eval/README.md) | Optional single-configuration benchmark execution and reports | Core, Network, Runtime specification, Improvement, Providers, Lab, and Eval |
| [Experiments](experiments/README.md) | Independent CLI, file defaults and public service composition | Run, Lab, Providers, Interactive and optional Eval; no reverse imports |

## Follow a request

| Step | Owner | Action |
|---|---|---|
| 1 | Run | Resolve configuration, construct the Provider, and assemble selected Lab components. |
| 2 | Application | Open the runtime and Session, start owned resources, and accept input. |
| 3 | Core | Record the user message and prepare the model context. |
| 4 | Context pipeline | Apply augmentation, externalization, and reduction. |
| 5 | Provider | Stream an assistant response into Core events and messages. |
| 6 | Core | Execute valid tool calls, record results, and continue or finish. |
| 7 | Application | Deliver frontend events and close resources when the runtime ends. |

The Session keeps canonical conversation facts. The model projection is the context sent to the Provider; it may contain additional information, external references, or summaries.

User attachments and image tool results share Core image blocks. Providers encode
them for the chosen protocol, including attributed Chat image observations after
the complete tool-result batch. Run freezes local attachments and retains granted
media resources; file tools use the selected local or SSH environment. See
[image submission](run/README.md#submit-images) and
[resource views](lab/tools/media/README.md). Timed file reads can return still
frames or [audio clips](providers/PROVIDER_GUIDE.md#send-audio-from-file-reads)
for compatible Chat models. Native video input, media generation and realtime
media remain unsupported.

Core checks [input capacity](lab/context_manager/budget/README.md) after
request transformations, including when no reducer runs. A reducer may project
a smaller history while the canonical messages remain available for recovery.

## State and recovery

| State | Meaning |
|---|---|
| Configuration | Saved choices; explicitly applied through Application or used on start/recovery |
| RuntimeManifest | Actual model, normalized mechanism parameters, declared implementation versions, prompt contents, and consumed artifacts |
| Session | Canonical messages, committed context decisions, manifest, and concise run/failure records |
| Live events | Frontend observation; not a complete persisted request trace |

Core enforces per-turn tool allowances and bounds consecutive truncated responses;
Run and Eval record effective host execution conditions (daily tool limit default 512).
[Runtime manifests](run/runtime/README.md#validate-a-runtime-manifest) record effective
execution parameters and resolved components. Terminal loop diagnostics distinguish
budget stops from normal completion without granting task success. See
[runtime rules](core/README.md#runtime-rules). Provider retries and monetary cost
require separate accounting.

Recovery validates recorded contents and required artifacts, then continues with current configuration. Complete environment snapshots are appended in the same Session when they change. It does not restore arbitrary Python objects, snapshot algorithm source, or replay requests with unknown cost. Details belong to [Run](run/README.md#recovery) and [Session](core/session/README.md).

## Choose an extension point

| Change | Owner | Boundary |
|---|---|---|
| Add a model service | [Providers](providers/PROVIDER_GUIDE.md) | Map API requests and streams. Keep account setup in [Connections](providers/connections/README.md). |
| Add an algorithm or tool | [Lab development](lab/README.md#develop-an-algorithm) | Implement a method under its owner and install through Catalog. |
| Declare settings or edit permissions | [Component syntax](runtime_spec/COMPONENTS.md) · [Catalog](lab/catalog/CONFIGURATION.md) | Separate supported fields from [experiment grants](experiments/CONFIGURATION.md). |
| Add an interactive command | [Terminal registration](interactive/terminal/README.md#register-a-command) | Consume Application contracts and injected services. |
| Add a benchmark | [Eval development](../fruitfly_eval/DEVELOPER_GUIDE.md#add-a-benchmark) | Consume the native runtime through an optional backend. |

Daily profiles, experiment baselines and candidates share one loader. Owners
supply YAML defaults. Ordinary saves preserve source references. Frozen exports
include effective parameters and declared resources. Run prepares replacement
resources before publishing changes. See [configuration ownership](run/configuration/README.md).

## Separate search, evolution and evaluation

| Operation | Responsibility |
|---|---|
| [Improvement kernel](improvement/README.md) | Execute one stage through injected services, enforce limits and retain receipts. |
| [Lab Improvement](lab/improvement/README.md) | Group frozen executions, select evidence, propose and assess changes. |
| [Run host](run/improvement/README.md) | Keep artifacts, check candidate identity and prepare verified changes for review. |
| [RSI](lab/rsi/README.md) | Coordinate adoption and the next generation through an explicitly composed host. |
| [Eval](../fruitfly_eval/README.md) | Execute a fixed configuration and collect official outcomes. |

[Grouping](lab/improvement/grouping/README.md) selects exact runs before
[evidence selection](lab/improvement/evidence_selection/README.md) chooses
detailed materials. Proposals retain citations, unknowns and comparison
conditions. Independent verification is required for persistent adoption.
A task backend must be registered explicitly. The experiment CLI runs one
requested stage at a time. See [stage contracts](lab/improvement/DEVELOPER_GUIDE.md).

Hosts supply [task material](lab/improvement/tasks/README.md) explicitly.
Ordinary chat does not populate a training set. Lessons enter retained state
only after review. Benchmark integrations use [Eval backends](../fruitfly_eval/backends/README.md)
and [native bridges](../fruitfly_eval/bridges/README.md).

## Delegate child tasks

[Subagent](lab/agents/subagent/README.md) is a Lab collaboration capability enabled in the installed default profile. Run constructs
independent child runtimes through the shared assembler; Core retains the loop.
A parent submission owns scheduling, attributed results and bounded retirement.
Interactive consumes a read-only monitor; Provider adapters contain no delegation
policy. Children have private Sessions and context state but may share file effects.
The model role defaults to executor inheritance and can select another catalog alias.

[Work products](lab/agents/work_products/README.md) retain attributed results.
A reference alone grants no filesystem access. Research roles keep independent
sessions and use the same context mechanisms through Catalog.

Agent workflow organizes work across steps. Context controls which information reaches each model request. [Task progress](lab/agents/task_management/README.md) connects revisioned Run storage to optional Lab mechanisms and [interactive controls](interactive/terminal/COMMANDS.md#follow-an-objective).
