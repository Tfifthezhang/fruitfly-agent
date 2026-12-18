# Runtime Preparation

[Up: Run](../README.md)

Assemble resources and prepare new or recovered runtime handles. Application owns startup, active-handle switching, cancellation, and retirement. This module does not add another lifecycle state machine.

| File / entry | Responsibility |
|---|---|
| [assembly.py](assembly.py): `build_runtime` | Construct Providers, assemble Lab components, and apply host permissions |
| [manifest.py](manifest.py): `RuntimeManifest` | Actual assembled runtime identity and serialization |
| [preparation.py](preparation.py): `RuntimePreparer.open` | Acquire a Session writer lease, verify recovery, bind injected services, return an unactivated handle |
| [activation.py](activation.py): `bind_activation` | Compose pre-commit and post-commit hooks around prepared handles |
| [recovery.py](recovery.py) | Session discovery, recorded bindings, manifest checks, and session paths |
| [permissions.py](permissions.py) | Host permission policy and minimal process environment |
| [tool_providers.py](tool_providers.py) | Drive enabled Catalog preparations and own resources before synchronous assembly |
| [media.py](media.py) | Bounded explicit local attachment reads and tool-result media registration through the shared rewrite port |

Preparation receives configuration selections, separate improvement/candidate/task material services, and explicit construction/presentation capabilities. It does not inspect a Factory, candidate store, improver implementation, or configuration draft. `PreparedRuntime` reports actual bindings to the composition root only when activation occurs. Successful activation commits the environment snapshot; changed mechanisms also commit a rebuilt model projection.

`build_runtime(model_specs=...)` optionally consumes frozen model specifications
instead of reading a catalog. `RuntimePreparer.open` accepts those specifications
and an isolated environment for draft application, using the same assembly and
recovery path as normal startup. Configuration owns the draft; preparation sees
only resolved inputs. Activation appends within the Session's synchronous
transaction so a failed host activation cannot publish an uncommitted environment.

An injected execution-description adapter supplies Session's optional execution
view independently of the local workspace path. Application exposes it after
backend startup succeeds; failed replacement retains the previous view. This
presentation data adds no probes or persisted schema changes.

Catalog registers object-owned improvement targets. The improvement host discovers execution and generator definitions without model requests, then constructs job-local stages after a frozen preview is confirmed. Preparation can create Session files and Provider clients; it does not execute Agent tasks. Failed preparation closes owned resources. Application cleans up failed startup. Activation hooks do not provide cross-process transactions or rollback arbitrary external effects.

Preparation uses [Session writer leases](../storage/README.md) scoped to one preparer. Configuration application recovers the already-owned Session without opening a competing writer. Both handles hold a lease until retirement or failed-start cleanup; Application serializes their use. An empty currently owned conversation can be rebound, while standalone empty-session recovery remains rejected.

## Validate a runtime manifest

[Assembly](assembly.py) selects the schema from the prepared service identities.
[Recovery](recovery.py) accepts versions 3 through 8. It validates each saved
digest against the recorded fields, then checks required artifacts.

| Schema | Recorded information |
|---|---|
| 3 to 6 | Historical fields as written. Recovery leaves absent limits unspecified. |
| 7 | Effective execution parameters and resolved harness inventory. Used when no external tool service identities are present. |
| 8 | The same runtime information plus verified service declarations and tool identities. |

Prepare enabled external tool providers before synchronous assembly. Pass their
declarations through `build_runtime(tool_providers=...)`. Missing preparations
fail explicitly. Startup approval and individual tool approval are separate.
Recovery checks declaration artifacts before launching current services and
creates fresh grants. Live status uses Catalog callbacks without transport
probes. See [MCP](../../lab/mcp/README.md), [Run recovery](../README.md#recovery)
and [Session](../../core/session/README.md).

No module-specific environment variables.

```bash
.venv/bin/python -m unittest tests.run.test_assembly tests.run.test_resources tests.run.test_cli tests.workflows.test_resume_history tests.run.test_host_services -v
```

Checks use fake Providers and temporary state.

Model identity includes the explicit service, request parameters and effective
transport policy. Providers retain exact continuation in Session messages and
validate model/credential/context bindings when used. Current configuration still
selects the runtime on recovery; an incompatible signed active tool turn fails
before a remote request. See [continuation rules](../../providers/PROVIDER_GUIDE.md#preserve-a-tool-conversation).

Assembly resolves [network policy](../../network/README.md) and supplies owner-scoped
HTTP options and SSH tunnel creation to Lab. Optional stdio services receive
proxy variables through the tool preparation contract.

Assembly supplies an optional generic secret resolver from the host environment to Lab. Selected [web tools](../../lab/tools/web/README.md) receive only the named search credential; keys are not added to manifest parameters or the minimal child-process environment. Construction makes no search or fetch requests.

The optional [SSH environment](../../lab/environment/methods/remote/README.md) uses this
resolver for its named account and password. Construction makes no SSH request;
Application startup connects and retirement closes it. Catalog permits a backend
to supply `with_permissions(policy, confirm=..., audit=...)`, returning a guarded
environment and authorizer for its path namespace. Assembly records that
authorizer's `identity()` when supplied, otherwise the host policy identity.
Authentication values never enter either identity.

## Run non-interactive tasks

The public [CLI](../cli.py) selects `PermissionPolicy.unrestricted(workspace)`
with `--unrestricted` for a fresh task in an externally isolated environment.
Assembly uses the selected policy's `prepare_environment` and `bind` methods.
The standard policy filters process variables and binds guarded authorization;
the unrestricted policy retains the backend and installs an explicit allow
handler. No tool or Core benchmark branch is required. Runtime manifests record
the effective strategy. Timeout, cancellation and cleanup remain unchanged.

`--approve-tools` retains ordinary single-call approvals and protected checks.
Both flags reject interactive/resumed launches and conflict with each other.
Eval invokes `--unrestricted` inside Harbor task environments. Agent configuration
contains no permission preference.

## Observe fresh-task model requests

`usage.py` supplies `ModelUsage`, `ObservedProvider` and `ObservedProviderRegistry`. Main and auxiliary requests are observed without admission limits. `FRUITFLY_MODEL_USAGE_PATH` writes atomic request receipts, reported usage and interruption status. Unknown usage stays unknown. SDK-internal retries and shell-issued calls remain outside this harness invocation count.

## Attribute auxiliary models and lifecycle

Run supplies Catalog's role resolver with exact non-secret model specifications.
Bindings carry a stable identity used by working-memory checkpoints; observations
and usage receipts retain model role, component and request IDs. Alias and inheritance bindings
are validated offline and resolved against the selected executor before assembly. I editor/assessor roles stay lazy until used, with their
owner-declared executor fallback. Model role metadata is separate from credentials.
Fallback slots and component-source ordering are normalized before hashing, so
saving equivalent configuration does not change runtime identity.

Preparation and recovery acquire the Session before binding observation. New-path
admission precedes diagnostic writes. Startup, close and queued submissions use
the same public facts as normal Agent phases. Session observation cannot authorize
replay of unknown requests or restore live background tasks.

[observations.py](observations.py) buffers preparation/startup facts until safe
publication. New sessions record the manifest first. Recovered sessions flush
lifecycle facts on the first actual Agent run; idle recovery leaves history intact.
Rejected startup and idle-only lifecycle facts use adjacent
`SESSION.jsonl.operations/*.jsonl`, encoded through the same Core Session codec.
The sidecar holds observations only and grants no recovery authority. Archive
failures are isolated from the primary startup/cleanup outcome.

## Host retained-state maintenance

[maintenance.py](maintenance.py) consumes registered workers and public retained
owners. Automatic idle scheduling and explicit `/memory run` share worker selection,
durable batches, validation and publication. Application supplies execution and
cancellation. The store leases
maintenance independently of its checkpoint lock. Another runtime can read
the checkpoint and append evidence while a worker runs. Explicit retry requires
the maintenance lease, so it cannot supersede a live call. Preparation accepts
injected state projection and frontend adapters; leaf runtime services do not
import improvement-host or adapter implementations. A prepared replacement starts
no maintenance requests. One-shot tasks disable mutable workspace state services;
normal and candidate content still use the shared assembler.

[clipboard.py](clipboard.py) reads local clipboard images through available
platform tools with a three-second deadline and the existing image byte limits.
The CLI injects this capability into terminal bindings. It makes no model request
and does not access the Agent's SSH execution environment. See
[image input](../../interactive/terminal/README.md#attach-local-images).

## Prepare child executions

[child_runtime.py](child_runtime.py) consumes the public Catalog prepared-runtime
contract and reconstructs the frozen profile with the owner's excluded delegation
component. Its explicit component-grant path validates an enabled parent subset,
freezes selected owner values, and re-projects documents without retaining removed
owners' prompts, artifacts or context installers. Host Core limits and permission
policy remain unchanged. Unsupported grants fail before child work. See
[inheritance controls](../../lab/agents/subagent/README.md#restrict-inherited-components).
Child Session, context state, Providers and stateful tools are independent.
The parent confirmation service is borrowed and never closed by a child. Actual
child manifests are retained with child history. External tool transports without
an independent inheritance contract are rejected before child model work.

RuntimeAssembly optionally supplies `run_loop`. Preparation injects it into the
ordinary InteractiveSession for both interactive and headless submissions. This
entry wraps Core execution with the Lab-owned scope and its final cleanup; no
algorithm-specific lifecycle state is added to Application. See
[Subagent lifecycle](../../lab/agents/subagent/README.md#own-the-execution-scope).

## Assemble restricted roles

[role_runtime.py](role_runtime.py) assembles Catalog owners marked `role_safe`
from effective profile values. The role supplies scoped tools and an actual
`resource-reader` capability; unrelated environment and tool installers are
excluded and recorded. Missing dependencies fail before model work. Compression
uses the ordinary reducer and Session artifact mount. The role read adapter
can retrieve its own archived public history without supplying new source
citations. Auxiliary Providers, measurements and context state remain independent.

`build_runtime` accepts an optional `work_product_store` for an attributed child
writer. Ordinary runtimes create a parent store beside their Session.

[Shared context conditions](../../lab/context_manager/budget/README.md) are
recorded in effective execution identity. New and resumed runtimes apply the
current budget before their next request. Restricted child runtimes retain parent
execution conditions even when their component subset omits the budget owner.
Historical manifests are validated against their original contents.

## Bind account connections

Assembly uses the same model resolver for API and account-backed models. Stable
non-secret account bindings enter runtime model identity; access-token rotation
does not change exact continuation. Session-derived request attribution is bound
through an optional public adapter capability. `usage.py` retains declared
service billing/allowance receipts separately from native token usage. Unknown
allowance remains unknown. See [Connections](../../providers/connections/README.md).


## Consume host model access

The CLI accepts `FRUITFLY_MODEL_ACCESS_FILE` as an explicit host-injected private
access descriptor. Providers validates its frozen models, account identities
and transports before assembly. Usage observation wraps the resulting registry
for main and auxiliary requests. The default CLI requires no descriptor.
See [model relay](../../providers/gateway/README.md). No Eval import is required.

## Bind media acquisition storage

The existing media reader/writer callbacks supply Session-granted storage to Lab.
Generic assembly mounts a media resource view independently of web enablement,
so recovered resources remain readable when the web-fetch tool is disabled.
Run injects an optional streaming port and executor media capabilities. This lets
tools retain originals larger than the image input limit and return bounded
observations. See [resource views](../../lab/tools/media/README.md).
Fetch requires both callbacks before construction; no HTTP occurs during setup.
See [the web owner](../../lab/tools/web/README.md#acquire-source-images).

[Media handling](media.py) retains explicitly selected local resources through Session grants. [Runtime preparation](preparation.py) binds resource attachment and optional task controls to Application.
