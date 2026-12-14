# Lab Catalog

[Up: Lab](../README.md)

[Register](#register-a-mechanism) · [Assemble](#assembly-contract) · [Credentials](#declare-credential-requirements) · [Model roles](#declare-auxiliary-model-dependencies) · [Targets](#configuration-and-targets) · [Source files](#files)

Register mechanisms, validate selections, and assemble a runtime deterministically. Run supplies workspace, Session, and Provider bindings; Catalog owns registration and assembly contracts. Object modules own target adapters; Improvement owns per-job stage contracts.

Start with [Register configurable components](CONFIGURATION.md) to expose a new
implementation through the shared H/S/I configuration protocol. See
[Component documents](../../runtime_spec/COMPONENTS.md) for the file grammar and
[Experiment configuration](../../experiments/CONFIGURATION.md) for edit grants.

## Register a mechanism

| Step | Action |
|---|---|
| 1 | Implement the relevant [Lab contract](../README.md#develop-an-algorithm). |
| 2 | Define a stable ID, concise distinguishing description, implementation/guide paths, contributions, parameters, dependencies, effects, and installer. |
| 3 | Add the definition to built-ins or use `builtin_catalog().extended(definitions)`. |
| 4 | Select the mechanism in a harness profile and inject the catalog into `RunApplicationFactory`. |
| 5 | Verify assembly, Application use, and cleanup offline. |

The [offline example](../../../examples/extensions/README.md) completes this path. The CLI does not scan Python packages for plugins.

Improvement registers editor/evaluator surfaces through an internal owner, with no daily mechanism switch. Per-job generator factories and stage bindings use the [public Improvement API](../improvement/README.md#extend-a-stage), independently of selectable runtime mechanisms.

## Files

| File | Responsibility |
|---|---|
| [components.py](components.py) | Offline `ComponentSpec` / `ResolvedHarness` inventory and actual assembly verification |
| [classification.py](classification.py) | Owner feature coordinates shared by menus and optimization inventory |
| [Parameter](adapters/parameters.py), [collection](adapters/collections.py) and [resource](adapters/resources.py) adapters | Shared owner validation, materialization and snapshots |
| [models.py](models.py) | Definitions, selections, and UI selection groups |
| [catalog.py](catalog.py) | Parameter, dependency, capability, and conflict resolution |
| [builtins.py](builtins.py) | Explicit built-in definitions and installers |
| [SSH registration](../environment/methods/remote/README.md) | Optional remote execution, credentials and namespace permissions |
| [assembly.py](assembly.py) | Assembly context, state, and installer execution |
| [maintenance.py](maintenance.py) | Typed maintenance requests, results, durable model-call boundary and worker contract |
| [tool_providers.py](tool_providers.py) | Async external-tool preparation, status and separate authorization contracts |

## Assembly contract

| Concern | Contract |
|---|---|
| Installer | Registration checks a synchronous callable accepting `(state, context, parameters)`; assembly checks its `AssemblyState` result. Run only when enabled. |
| Validation | Disabled selections still validate ID and parameters; dependencies are not automatically enabled. |
| Unknown mechanism | Raise `ValueError` with available IDs; remove the selection or [register a mechanism](#register-a-mechanism). |
| Reduction parameters | Use the selected owner's strict working-memory instructions and settings. |
| Ordering | Satisfy ID/capability dependencies, then use `(install_order, mechanism_id)` among eligible mechanisms. |
| State | Preserve existing capabilities with replacement helpers; mutable hubs must belong exclusively to the candidate runtime. |
| Context stages | Match declared phases and counts; stage IDs use the mechanism ID or its dotted prefix. |
| Reduction | One slot; supply a reducer or a reduction stage, never both. |
| Hooks and callbacks | Clone registries before adding hooks; callback wrappers preserve existing behavior and define merge order. |
| Owned resources | Call `context.own(resource)` immediately after construction; borrowed resources remain with their owner. |
| Returned components | Transfer ownership on return, including when later contract validation fails. |
| Lifecycle | Assembly rejects non-callable declared startup, close and recovery methods. Application deduplicates by identity, starts components, and closes owned objects in reverse order. |
| External effects | Declare effects accurately; declarations do not create isolation, hot reload, or rollback. |
| Implementation identity | Explicit `implementation_id` enters the manifest; it is not an automatic source hash. |

`AssemblyContext` supplies workspace, Session, main model, `provider_resolver(profile, max_output_tokens)`, and optional artifact readers/bindings. Installers must not run research jobs or call models during assembly. Failed assembly prevents activation but does not roll back arbitrary file writes.

Component owners must test startup, failure cleanup and recovery/replacement
before exposing a selectable implementation. Catalog and assembly checks apply to
all hosts; opening a menu does not construct algorithms or run admission tests.

## Prepare external tools

`MechanismDefinition.tool_provider(parameters, ToolProviderContext)` optionally
prepares dynamic tool declarations asynchronously. Run calls it only for enabled
mechanisms before `build_runtime`. The context supplies workspace, secret lookup,
startup approval, immediate resource ownership and content-addressed artifact I/O.
Return `PreparedToolProvider` with frozen tools, resources, compact identity,
one external authorization policy per tool and a read-only status callback.
Register each resource through `context.own` before awaiting startup so later
failures can clean it up. Configuration discovery never invokes this callback.

Pass prepared results through `AssemblyContext.tool_providers` and
`resolve_harness(..., tool_providers=...)`; the installer adds exactly those tools.
Synchronous assembly rejects an enabled provider without preparation. An offline
inventory cannot claim dynamic names before preparation. Generic status/startup
views keep transport logic out of Run and Interactive. See [MCP](../mcp/README.md)
for the implemented stdio provider and its limits.

## Configuration and targets

Use [configuration.py](configuration.py) as the public import path. The
implementation follows the direction of the data.

| Step | Owner |
|---|---|
| Declare a component | [Surfaces](surfaces.py) |
| Resolve owner defaults and validate a profile | [Normalization](normalization.py) |
| Inspect components and permitted edits | [Inventory](inventory.py) |
| Bind candidate values or reset a reference | [Bindings](bindings.py) |
| Prepare retained content and workspace resources | [Content inputs](content_inputs.py) |
| Freeze a profile with its declared resources | [Materialization](materialization.py) |


`MechanismDefinition.prepare_targets(state, context)` optionally exposes object-owned
adapters independently of mechanism or search enablement. It runs after assembly and must be idempotent. It may
consume declared artifacts and register targets; it must not start Providers,
research or external execution. Disabled capabilities must not consume bindings
for tools that are absent. Returned resources follow normal construction ownership.


`MechanismDefinition.setup` optionally declares `MechanismSetup` from
`catalog.models`: ordered parameter fields, required fields, hidden
`SetupCredential` inputs bound to secret-variable parameters, and setup guidance.
Run projects this metadata into Interactive's generic setup contract. Forms
collect secrets separately from parameters, validate each field, review with
hidden values, and stage selection only after confirmation. Backend-specific
validation stays with the definition. Configuration makes no backend connection.

`MechanismSetup.credential_resolver(parameters)` optionally computes hidden fields
from the current form values. It returns `SetupCredential` declarations, never key
values. `definition.setup_credentials(parameters)` validates the resolved fields.
A credential's `variable` can declare the resolved secret name; blank retains the
existing binding to the named string parameter. `allow_whitespace=False` is suitable
for API keys; its default preserves credentials such as SSH passwords. Ordinary
form fields and hidden values use separate mappings, so a visible variable-name
field may also name its corresponding hidden credential binding. Declarations
within each mapping must remain distinct.

Run and Interactive pass pending non-secret values to form projection and
validation. The terminal refreshes credentials after ordinary fields, so changing
service or variable in the same form changes the credential binding without
staging partial configuration. Static SSH setup declarations remain supported.

Every `MechanismDefinition` declares a nonempty single-line descriptor description,
an explicit `implementation_path` to a Python file, and `documentation_path` to a
Markdown guide. Registration rejects missing paths, parent traversal and control
characters. Paths are declared by the owning algorithm; frontends do not infer
them from imports or inspect source. Built-in checks verify that files exist and
descriptions differ. Paths describe the installed package or extension source;
the terminal does not open an editor or execute them.

`input_parameters` explicitly names user-provided resources or content that remain
editable in ordinary configuration, such as knowledge roots, memory thresholds and HTTP
endpoints. Other tuning parameters remain validated YAML settings. Display paths
and field visibility do not enter runtime identity. All effective parameters and
implementation IDs continue to do so.

| Declaration | Use |
|---|---|
| `selection_group` and label | Generate an algorithm selector for a shared responsibility. |
| `exclusive_group` | Prevent incompatible simultaneous implementations. |
| `provides/requires_capabilities` | Require a unique enabled provider of a capability. |
| `artifact_slots` | Declare consumed named text bindings. |
| `text-target:ID` component | Register an object's snapshot, validation, and trial adapter. |
| `GeneratorRegistry` | Declare per-job candidate generators through the Improvement API. |

Selection groups share display placement and exclusivity. Display metadata does not enter runtime identity; effective parameters and implementation IDs do. See [Algorithms](../improvement/targets/README.md), [Improvement](../improvement/README.md), and [Harness configuration](../../run/configuration/README.md).

No Catalog-specific environment variables. Catalog itself makes no model requests; selected mechanisms declare their own effects.

Use optional integer `MechanismDefinition.display_order` for menu placement.
The configuration view falls back to installation order and breaks ties by ID.
Dependency resolution and installation always use the runtime ordering rules.

`MechanismDefinition.feature_path` declares one functional owner path for menu
placement, mechanism discovery and optimization inventory. H/S/I is an independent
axis describing what changes. Conflicting labels/orders for the same path fail. 

```bash
.venv/bin/python -m unittest tests.lab.test_catalog tests.run.test_configuration tests.run.test_assembly -v
```

## Assemble host permissions

[permissions.py](permissions.py) exports `PermissionPolicy` and `apply_permission_policy`. The latter delegates to the selected policy’s `bind` method. The standard strategy attaches an authorizer and wraps the execution environment; `PermissionPolicy.unrestricted(workspace)` keeps the backend and allows tools explicitly. `prepare_environment` supplies the selected strategy’s process environment before installers run. Run imports these public host entry points rather than concrete environment implementation modules. This host policy is not a selectable research algorithm and cannot be disabled by a model-edited mechanism selection.

`AssemblyContext.process_environment` supplies an explicit minimal environment to owned process backends. IPython uses it at process startup; Providers retain host-managed credentials.

`AssemblyContext.secret_resolver(name)` is an optional host capability for selected network tools. It defaults to absent for existing callers. Run binds its secret environment lookup; Lab does not read ambient environment variables. Returned values must stay out of selection parameters, manifests, process environments and errors. The [web tools](../tools/web/README.md) use this capability for search credentials without making requests during construction.

## Describe the execution environment

Catalog exports `ExecutionEnvironmentDescription` and
`EXECUTION_ENVIRONMENT_COMPONENT` from [Environment](../environment/README.md).
An environment installer can register
`state.with_component(EXECUTION_ENVIRONMENT_COMPONENT, description)` with the
backend's display label, working directory and optional server address. Publish
only non-secret text; never include authentication values or transport objects.
This adds no connection or health request. Run translates the installed view into
Interactive status; Application exposes a replacement only after successful startup
and activation. Backends without a description remain supported and display
Unavailable. Permission wrappers do not alter this metadata.

`MechanismDefinition.execution_description(parameters, workspace)` optionally
returns the same description before assembly. This pure callback receives
normalized non-secret parameters and the local workspace; it must not construct
resources, resolve credential values or make requests. Run uses it in the offline
[startup panel](../../interactive/terminal/features/startup/README.md). Missing
callbacks display the selected environment's label. Local and SSH registrations
provide descriptions; an offline selection is not an activated runtime or health check.

## Declare credential requirements

`MechanismDefinition.credential_variables(parameters)` optionally returns a tuple
of secret environment variable names. The callback is pure and offline: it must
not read values, construct resources or make requests. It receives normalized
parameters so conditional backend requirements and overrides have one owner.
`definition.required_credentials(parameters)` validates, deduplicates and sorts
these names. `catalog.required_credentials(selections)` also validates selections
and collects requirements from enabled mechanisms only. Unknown/duplicate
selections and invalid variable names fail explicitly.

Assembly resolves declared names through the host's `secret_resolver` before each
installer. Missing values fail before that installer constructs resources. The
installer receives a snapshot resolver limited to those declared names. Mechanisms
without this declaration retain the existing assembly context behavior. Secret
values never enter metadata, parameters or manifests. Configuration consumes the
same declaration to show set/missing status; Eval uses it to forward credentials
to task containers without tool-specific branches. Setup form credentials remain
independently declared through `MechanismSetup`; existing forms are unchanged.

## Declare auxiliary model dependencies

Declare `MechanismDefinition.model_role_parameters` as a mapping from a role
name to `ModelRoleRequirement` in [model_roles.py](model_roles.py). Each requirement
names its strict string parameter, purpose, pure `required_when` predicate,
optional explicit `fallback_role`, and lazy-construction metadata. Conditions
receive normalized parameters and must return a boolean without side effects.
`definition.model_profiles(parameters)` and
`catalog.required_model_profiles(selections)` derive dependencies from these same
declarations. There is no separate dependency callback or role registry.

Installers use `context.provider_for_role(role, max_output_tokens)` for active
requirements. The host supplies aliases through `models.roles`; a required blank
binding fails only when its owner disables fallback. `ModelRoleRequirement`
defaults `fallback_role` to `executor`; owners may explicitly set it to `None`.
Templates and `component_profile` exports retain `{inherit: executor}` positions
for all declared executor-fallback roles, including roles whose mechanisms are not
selected. These positions make no requests and construct no clients. Reuse follows
the [shared model-binding grammar](../../runtime_spec/COMPONENTS.md#bind-models-once).
`catalog.resolve_model_roles(selections, roles)` reports the same active bindings
used by installers, including parameter overrides. Run records the resolved
non-secret model identity; calls retain role, component
and request attribution even when several roles use one model. Provider bindings
forward counting and continuation capabilities. Construct and own resources through
the normal assembly path. Lazy roles must not create clients during configuration
inspection or ordinary Agent startup.

| Role | Owner | Admission |
|---|---|---|
| `working_memory` | Working memory | Inherit executor by default; optional alias override |
| `context_summary` | Layered compaction | Inherit executor in hybrid mode; inactive in deterministic mode |
| `context_query` | IPython | Inherit executor by default; optional alias override |
| `editor`, `assessor` | Component improvement | Lazy; declared executor fallback |

Eval stages the main model and active execution dependencies with their named
credentials. Unused I role metadata does not grant a task container model access.
Model bindings stay protected from prompt/parameter candidate grants.

## Register experiment dependencies

Retained memory and Skill libraries, their frozen text resources and local knowledge register initial state through `persistent-state-snapshots`. Run also records maintenance control state when the host enables retained updates. Live HTTP context registers an `experiment-blockers` reason because responses cannot be frozen. Installers register capabilities without taking snapshots or starting model work. Custom mechanisms must register each persistent dependency they read; arbitrary plugin heap state and external services remain unsupported. See [Algorithm versions](../improvement/targets/README.md) and [Original task experiments](../improvement/README.md).

## Declare per-job improvement support

Per-job candidate generators register through `GeneratorRegistry`; stage factories are injected with `StageBindings`. Catalog owns mechanism construction and object adapters, without a parallel algorithm selector or method binder.
## Resolve one harness inventory

`resolve_harness(profile, catalog)` reads enabled selections and owner declarations
without constructing Providers or running installers. `ResolvedHarness.select`
checks configured component existence, execution capabilities and H/S/I roles.
Availability is not authorization: experiments explicitly select editable IDs.
Absent owners provide no editable state. Unsupported explicit selections fail
rather than enabling mechanisms or silently removing components.

Enabled mechanisms declare actual native tools. Each tool owns editable H
description text and protects its schema, implementation and permissions. Components use `component_specs(parameters, enabled)` returning `ComponentSpec`
values. The callback is pure and receives normalized enabled parameters; disabled
owners receive an empty mapping. Owners with no active component return an empty
tuple. Object-target preparation and this declaration must agree.

`component_validator(component_id, options, inventory)` optionally validates
component-owned search options offline. `execution_fields` declares controlled
scalar runtime settings. No component names are interpreted by the experiment CLI.
Actual assembly verifies declared tools, targets and roles before execution and
records the final schema and effective execution values.

Run, Lab and Eval consume the [shared runtime specification](../../runtime_spec/README.md);
Catalog retains mechanism dependency, conflict, parameter and component ownership.
Host execution conditions remain protected and are recorded without a selectable adapter.

```bash
.venv/bin/python -m unittest tests.lab.test_harness_inventory tests.experiments.test_harness_validation
```

`AssemblyContext.resources` provides read-only runtime references. The host may
supply an isolated `execution_env` and declare `agent_hooks_from_host` when trial
setups already own request hooks. Catalog preserves one resource and hook owner
per runtime; these are host capabilities, not selectable algorithm settings.

## Inspect parameter sources

Each parameterized owner registers one YAML default resource through its existing
definition or configuration surface. [defaults.py](defaults.py) resolves
`{default: true}` and validates H/S/I identity; [configuration.py](configuration.py)
preserves ordinary references and freezes complete execution parameters.
[Configuration admission](CONFIGURATION.md#register-one-default-parameter-document)
defines the registration contract. Defaults are read offline and never imply
permission to optimize a field.

`research.configuration_targets` prepares explicitly granted surface/parameter targets without starting a task environment; owner validation and ordinary parameter codecs still apply.

Research target construction freezes the complete available owner set, including
unselected retained and parameter surfaces. Explicit grants constrain edits rather
than truncate the configuration. Public owner factories receive registered defaults,
retained bindings and model parameters. Shared materialization exports candidates
without starting task environments.

[optimization.py](optimization.py) owns shared default selection, current-mode
owner grant expansion and candidate configuration tables. Consumers do not encode
component-name exclusions. Owner declarations default native tools on, File memory
and I roles off; explicit experiment scopes retain precedence. Research parameter
targets use the same owner-admitted fields as normal runtime targets.

[agent_runtime.py](agent_runtime.py) defines `PreparedAgentRuntime`, the host-prepared
Core configuration, context pipeline, manifest and start/close callbacks consumed
by child executors. Its optional `run_loop` lets an explicitly prepared role
retain a managed delegation scope; the default remains the ordinary Core loop.
AssemblyContext optionally supplies a child runtime factory
and artifact service. Consumers must not shallow-copy mutable tool or context
state from a running parent.

## Resolve shared execution conditions

`resolve_execution_conditions(profile, catalog)` projects declared execution
conditions without constructing Providers or environments. An owner's optional
`execution_projection` returns strictly validated execution values; changed paths
must belong to its declared `execution_fields`. Duplicate ownership fails.
`prepare_agent_config(config)` supplies an isolated shared measurement scope for
independently hosted Agent invocations. Run consumes these public entries rather
than importing concrete measurement implementations.

[Context budget](../context_manager/budget/README.md) uses these contracts for all
reduction methods and requests without reduction. Its complete effective values
enter the execution receipt and frozen identity.
