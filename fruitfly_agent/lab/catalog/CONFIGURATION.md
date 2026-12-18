# Register Configurable Components

[Up: Catalog](README.md)

Every selectable runtime or improvement capability needs a registered configuration
position. Internal helper classes do not need their own configuration entry.
Use the [component document grammar](../../runtime_spec/COMPONENTS.md); do not add
algorithm-specific parsing to Run, the terminal or Eval.

[Owner](#choose-the-owner) · [Mechanism](#declare-a-mechanism) · [Defaults](#register-one-default-parameter-document) · [Edit permissions](#declare-editing-separately) · [State](#declare-state-and-resources) · [Checks](#verify-the-registration)

## Choose the owner

| Capability | Owner and registration |
|---|---|
| Tool, environment or context mechanism | Owning Lab module, composed by Catalog |
| Candidate generator | Improvement `GeneratorRegistry` |
| Round flow and incumbent retention | Fixed Improvement engine; stopping conditions remain separate |
| Completed assessment and comparison | [Assessment](../improvement/assessment/README.md) owns measured and model-based methods. |
| Task execution | Execution registry |
| Model protocol | Providers |
| Media reads | Run supplies the executor's [input capabilities](../../providers/PROVIDER_GUIDE.md#send-audio-from-file-reads) through `AssemblyContext.media_capabilities`. Tool instructions cannot grant it. |

These implementations keep their own execution interfaces. Shared configuration
declarations provide discovery, validation and composition, not one universal
algorithm implementation. Registration and inspection must remain offline.

## Classify mechanisms and optimization together

Declare `feature_path` as a tuple of `FeatureNode(id, label, order, description="")` values.
`classification.py` supplies built-in coordinates; extensions can add nodes.
Catalog validates a nonempty path and rejects conflicting node metadata. Menus,
configuration inventory and `ComponentSpec.feature_path` derive from that one
owner declaration. Use a short noun phrase for the label and explain the effect in the description.
An empty node description inherits help from another declaration of the same
path. Conflicting nonempty descriptions fail registration. Optional integer
`display_order` affects menu placement only. Neither field belongs in profile YAML.
Keep stable path IDs for optimization discovery.

| Functional path | Mechanisms and attached surfaces |
|---|---|
| Execution | Base-prompt H surface through an internal owner |
| Environment | Local and Remote implementations; protected host bindings |
| Tools / Files and shell, IPython, Web, MCP | Native H tools or protected external services |
| Agent workflow (`agents`) | Task management, Task verification, Work products and Subagent H |
| Context / Augmentation | Task context H |
| Context / Augmentation / Memory | File memory H; retained notes S |
| Context / Augmentation / Skills | Progressive loader H; installed procedures S |
| Context / Augmentation / Local knowledge, Live HTTP, Information selection | Read-only connectors and shared editable H projection policy |
| Context / Externalization | Selective externalization or Programmatic Context (RLM) H |
| Context / Reduction | Layered compaction or working memory H |
| Improvement | Editor/evaluator I surfaces through an internal owner |

H describes ordinary execution policies and prompts, including the maintenance
that updates S. S is retained content plus provenance/resources. I describes how
improvements are edited and evaluated. A prompt's text format does not determine
its role. Native tool descriptions and memory extraction prompts therefore remain
H; Skill bodies remain S; instructions for editing either belong to the I editor.
This classification does not grant candidate authority or execution capability.

## Declare a mechanism

A `MechanismDefinition` already supplies parameter descriptors, dependencies,
effects, installation, model/credential requirements and lifecycle ownership.
Its ID is selectable in a component document without another parser branch.
`configuration_role` defaults to H. Attached retained-content surfaces explicitly
declare S; editor/evaluator surfaces declare I. `configurable=False` marks an
internal owner whose surfaces remain available without a selectable mechanism.

```yaml
id: example-note
role: H
implementation: example-note
parameters:
  note: Use the task evidence.
```

`example-note` is a placeholder extension ID. Register its definition before
loading this document. Unknown fields fail through its parameter descriptors,
including when disabled. Parameter defaults belong to the definition once.

Compose extensions with `builtin_catalog().extended(definitions)` and pass that
catalog to `RunApplicationFactory(catalog=...)` or
`load_system_config(path, catalog=...)`. The CLI does not scan Python packages or
execute import paths supplied in YAML. The [offline extension](../../../examples/extensions/README.md)
demonstrates executable registration and fake-Provider assembly.

## Expose an additional configuration surface

Use `configuration_surfaces` when an owner exposes a distinct prompt, guidance,
execution or I setting surface. A `ConfigurationSurface` declares:

| Field | Contract |
|---|---|
| `id`, `role` | Stable component identity and H/S/I role |
| `binding`, `key` | Registered projection into prompt, artifact, configuration or settings |
| `normalize` | Pure field/default validation; no clients, files or model calls |
| `encode`, `decode` | Exact text projection when applicable |
| `edit_options` | Optional field-grant normalization into the owner's candidate adapter |
| `restore`, `artifact_slot` | Restore exact adopted text and declare its owned slot; settings and artifact bytes must agree |
| `default`, `reference` | Optional pure derived defaults and canonical built-in text identities |
| `standalone` | Prepare the surface without an enabled selectable parent; default false |
| `optimization`, `target_factory` | Declare both together; shared assembly constructs and verifies the target |
| `kind`, `schema` | Retained content/instruction identity reported in the same inventory |

A surface does not install its owner twice. Attached S content is prepared before
the loader, and inherits its functional classification without becoming a mechanism.
An S document alone does not activate its H loader.
An explicit surface and a frozen artifact must describe the same effective value.
Candidate bundles preserve exact artifact bytes as well as readable values.

Model-role dependencies use `model_role_parameters` with `ModelRoleRequirement`
values. Declare the parameter, purpose, condition, explicit fallback and lazy
construction in one owner definition. They bind catalog aliases or `{inherit: executor}` references in `models.roles`; they
are not credentials and cannot appear in component parameter documents. See
[auxiliary model admission](README.md#declare-auxiliary-model-dependencies).
Declared fallback slots are normalized before manifest recording even when their
owners are disabled; this does not construct auxiliary Providers. Ordinary saves
retain these slots so developers can assign a model without discovering hidden fields.
Keep Provider-specific validation in Providers and component-specific validation
in the owning module.

## Declare editing separately

Configuration support does not imply candidate editing. Every new selectable
algorithm must ship a meaningful Improvement surface through its owning module's
public registration entry, normally `improvement.py`. Design this surface with the
algorithm, rather than adding it after runtime implementation. See
[Lab design rules](../README.md#design-for-improvement).

A mechanism uses `configuration_edit`; a separate surface can use `edit_options`.
Both resolve
the [experiment's field grants](../../experiments/CONFIGURATION.md#inspect-configuration-before-models)
through the owner. The corresponding target must validate each candidate and
actually apply it in a supported runner.

The owner declares mutable prompts/content and parameter fields, protected
invariants, H/S/I identity, state isolation and the candidate lifecycle. Reuse
`MechanismDefinition`, `ConfigurationSurface` and existing target/execution ports;
the module entry is a composition boundary, not another global registry. Place
selectable implementations under the owner's `methods/`, with module-level
registration and shared services outside it.

| Support | Required evidence |
|---|---|
| Configurable | Strict fields/defaults, dependency checks and successful ordinary assembly |
| Editable | Owner adapter, authorized fields/bounds, rejected forbidden changes |
| Runnable candidate | Changed values observed in actual isolated execution and identity |
| Activatable | Owner binding, independent verification and Application lifecycle support |

Unsupported operations must report a reason before model work. Parameter
visibility alone is insufficient. Existing jobs preserve component IDs, owners,
roles and schemas; adding/removing components is not an available candidate edit.

## Declare state and resources

Stateful components must define initial content, reset/update rules, trial sharing,
snapshot requirements and recovery. Reuse registered retained text and snapshot
sources where applicable. An uncapturable external dependency must block an
experiment instead of pretending to be reproducible.

Register owned resources immediately with `context.own`; clean up failed
construction, startup and cancellation. Declarations do not provide OS isolation,
arbitrary source deployment or automatic rollback.

Retained collection declarations expose protected `storage_scope` as `workspace`
or `user`. Run resolves physical stores from that declaration. The File memory
owner declares user storage; Skill libraries retain workspace storage and declare the dedicated
`storage_directory` name `skills`. Daily Run resolves workspace and personal
sources before assembly. Personal publications enter through an injected
document view and never become maintenance evidence. Frozen roles only use the
declared snapshot inputs. This
metadata grants no candidate editing authority. Worker requests, results and the
injected durable call boundary use [maintenance contracts](maintenance.py).
Completed maintenance and human edits retain operation receipts. Normal upkeep
validates and atomically publishes through the owner host policy;
Improvement candidates retain their independent verification and activation rules.
Frozen trials include complete declared content and maintenance resources and
receive no personal-directory fallback.

## Verify the registration

Cover ordinary configuration, disabled behavior, invalid fields, dependency
conflicts, construction/startup failure and cleanup. For editing, show that a
changed value reaches the runner and manifest while the source stays unchanged.
Use fake Providers and temporary workspaces. Real service checks require an
explicit integration run. See [Architecture tests](../../../tests/architecture/README.md)
and [Contributing](../../../CONTRIBUTING.md).

`configuration_snapshot(parameters, workspace)` declares bounded local resource
capture for configuration export. It returns the owner's existing `StateSnapshot`;
`configuration_resources` merges files and rejects conflicting writers. Workspace Skill and local-knowledge owners reuse their ordinary resource capture.
Retained memory and Skill libraries freeze their configuration-owned S documents
and generated read resources through their target owner.
The materializer copies only supplied registered files under `resources/` and
records their workspace paths and hashes. Live services remain external
requirements. This callback is separate from pure parameter normalization and runs
only when explicitly freezing/exporting resources.

A surface may declare a pure `default` callback for inspection/materialization
without creating a runtime or opening a service.


## Expose parameter candidates

Declare `MechanismDefinition.parameter_paths` to map installer parameter names to
public `instructions.*`, `settings.*` or `content.*` paths. The ordinary loader,
inspection, candidate export and activation use the same codec in `parameters.py`.
`editable_parameters` defaults scalar descriptor paths to `settings.<name>`;
owners map model-facing prompts and retained content explicitly. Every editable
field needs a nonempty description, type, current/default value and constraints.
Optimization descriptions and experiment grants use the exact full
`parameters.<category>.<name>` path. Internal installer names are not a second
public configuration format.


[Parameter adapters](../improvement/components/README.md#edit-owner-parameters)
reuse ordinary normalization and assembly. Built-in Bash, layered compaction, working memory, Web and
IPython owners declare explicit editable parameter whitelists. Discovery still
constructs no clients. Their targets require `configuration-materialization`;
unsupported runners reject the edit. I editor/evaluator prompts use fixed-I comparison instead
of ordinary task scores. Evidence response page size and independent phase times remain fixed experiment settings. Authorize fields
and numeric bounds through the existing experiment grants; model bindings and
secret values are not editable parameters.

`normalize_configuration_binding` is the public pure projection used for H identity.
It applies the owning descriptor's normalization before hashing, so a valid JSON
number and its assembled numeric value cannot produce different candidate identities.
Run injects this projection into version construction; activation still validates
the actually assembled runtime.

## Enforce algorithm readiness

`LabCatalog.require_optimization()` runs before Run constructs runtime services.
Every algorithm needs an executable component/parameter declaration. Native tools
expose their own descriptions and explicitly allowed settings. Infrastructure
connectors declare `OptimizationCoverage`: `protected` explains immutable
responsibilities; `shared` names the actual active optimization components controlling
their behavior. Shared components must exist in the resolved inventory. This is not
permission to expose an algorithm without an optimization surface. Assembly
verifies that declared targets actually exist; component admission also checks
timing, boundary and runner capabilities through the
[optimization protocol](../../improvement/contracts/README.md#declare-optimization-surfaces).
Information retrieval limits, Skill catalog size and programmatic offload
thresholds have owner-controlled parameter adapters. Their shared configuration
candidates require configuration materialization; incompatible or missing backends
reject unsupported parameter changes before model work.

Owner declarations set `default_selected` on component and optimization metadata.
Tool parameter owners set it false: discovery still reports availability, while
automatic experiment/chat selection excludes them. Explicit grants remain valid.
Assembly checks that declarative and executable defaults agree.

## Register one default parameter document

`MechanismDefinition.default_resource` and `ConfigurationSurface.default_resource`
select an explicit `(package, YAML resource name)` owned by the registration.
The document uses the public component envelope with its fixed H/S/I `role`.
Keep each parameter's default value there once. Constructor factories and
parameter descriptors derive those values; schema types and constraints stay in
Python. Model aliases remain system roles, outside parameter documents.
Owners without parameters can use an empty derived document without a YAML file.

[defaults.py](defaults.py) resolves registered defaults and records package
receipts. It verifies component identity and role, and requires every non-model
mechanism parameter exactly once. Catalog refreshes descriptor defaults from the
owner resource; it neither executes installers nor creates Providers.
Configuration parsing never imports a package named by user YAML.

Normal saving preserves source intent. `component_profile(..., freeze=True)` and
`materialize_system` expand complete parameters for isolated execution. Candidate
`parameters.yaml` files retain protected identity and role. String and numeric
changes use the same typed owner validation and existing grants. A single
canonical document supplies each version; text projections and artifact bindings
are derived execution representations, not independent editing locations.

When deriving a new mechanism from an existing definition, register its own
`default_resource` or explicitly clear that field and supply descriptor defaults.
A resource declaring another component ID or role is rejected; cloning a Python
dataclass does not transfer ownership of the original component document.

## Register a grouped delegation capability

[Subagent](../agents/subagent/README.md) registers one H component whose declared
effects include five distinct tool names. Its model requirement supplies the
`subagent` role with executor fallback. Each tool instruction and the child
instruction has a separate owner field; parameter targets protect model bindings,
limits, schema, authorization and lifecycle invariants. Nested
`settings.protocol.*` and `settings.results.*` paths are ordinary owner-declared
parameter paths, shared by inspection, component loading and freezing. Cross-field
validation rejects default waits/list sizes above maxima and oversized summary
previews before runtime work. See [Subagent controls](../agents/subagent/README.md#configure-protocol-and-result-controls).

## Bind stage-oriented research controls

Research intent lives in `.fruitfly/improvement.yaml`: `research`, `baseline`,
`stages` and `next.stage`. Stage-local inputs, allowances, output aliases and
proposal grants do not duplicate component parameters or model bindings.
Stage definitions are exposed through the public Lab host API; Catalog remains
the authority for H/S/I fields, defaults, model roles and candidate validation.
See [research controls](../../experiments/CONFIGURATION.md) and
[the operational developer guide](../improvement/DEVELOPER_GUIDE.md).

Changing research controls does not rewrite component source files. Ordinary
component saves preserve references; frozen candidate exports materialize all
values. Published history is an output projection and never modifies authored
research intent.

Owner declarations may use an `object` parameter for a structured mapping, such
as named research workers. Values must be finite JSON-shaped data with string
keys. The component owner validates its exact schema and execution constraints.
YAML retains a readable mapping; the generic interactive value editor accepts a
JSON object. Defaults are copied rather than shared between configurations.

Editor and evaluator I surfaces register defaults from their concrete `methods/`
packages. Their complete effective documents include `instructions` and protected
presentation `settings`. Ordinary workspace customization can set both; candidate
grants admit instruction fields only. Runtime stage-time defaults are protected
infrastructure owned by Improvement contracts, outside selectable Catalog surfaces.
Both use the same strict Core YAML decoder; references and receipts remain owned
by Runtime specification.

The standalone [evidence-selection I surface](../improvement/evidence_selection/README.md)
uses the same settings projection, field grants, frozen snapshots and candidate
adapter as other owned research components. It selects investigation materials;
it does not alter task execution or observation authority.

## Assemble restricted hosts

`MechanismDefinition.role_safe` is protected owner metadata admitting an installer
to restricted tool-using roles. Such hosts project effective selections without
changing parameters or enabling explicitly disabled components.
`AssemblyContext.host_capabilities` declares real injected capabilities. Resolution
requires exactly one selected or host provider for each capability. A host
`resource-reader` must implement scoped archive readback; declarations alone do
not authorize filesystem access. The same owner installers, defaults, grants and
state isolation apply to daily, child and research execution.

The [work-products](../agents/work_products/README.md) H owner declares working-file
tools and editable guidance. Runtime stores and integrity controls remain protected.

## Declare shared context conditions

`H.context-budget` configures reduction thresholds relative to model input capacity through ordinary component documents. Its owner declares controlled
`context_budget.*` execution fields and uses the common parameter adapter.
Only trigger/target ratios are candidate editable. The model binding owns capacity.
See [budget ownership and defaults](../context_manager/budget/README.md).
Reduction implementations cannot bypass final Core admission. Ordinary saves
preserve references; candidate/export documents freeze effective values.

Research role recovery settings use the existing owner surfaces.
`improvement-editor.parameters.settings.max_repair_attempts` is configurable and
frozen but protected from instruction candidate grants. The evidence-selection I
surface declares `material_policy` and `optional_categories` under
`parameters.settings`. Ordinary grants, isolated trials and source/resource
identity apply. Shared evidence error bounds and submission/source validation are
protected infrastructure. No additional parameter registry or model-role binding
is introduced. See [editor](../improvement/editor/README.md) and
[evidence selection](../improvement/evidence_selection/README.md).

## Configure large retained investigations

Evidence selection admits additional material categories through its I owner
and field grants. Grouping owns task and execution composition. Candidate file discovery exposes
actual `harness/` files through the same editor target directory. Research worker
blocks and reading limits remain protected evidence services; visibility grants
no editing authority. See the [large batch recipe](../../../examples/experiments/large-batch/README.md).


Standalone Improvement settings include `improvement-grouping` for frozen-pool
composition, `improvement-scheduling` for multi-group generation scheduling
(`sequential_stratum` vs `parallel_tournament`), and `improvement-comparison`
for method selection. Their default component resources own the method names
and defaults. See [Grouping](../improvement/grouping/README.md),
[Scheduling](../improvement/scheduling/README.md) and
[Comparison](../improvement/assessment/README.md#compare-explicitly-paired-measurements).


Model account connections are Provider infrastructure, not selectable Lab
algorithms. Account references, endpoint/authentication policies and model-directory
caches create no editable Improvement fields or additional parameter registry.
Role bindings still use `models.roles`; enabled algorithms consume their resolved
Provider through the existing assembly. See
[connection ownership](../../providers/connections/README.md).

Organizer reading and repair instructions remain owner resources in
`organizer/methods/layered/defaults.yaml`. Evidence tool guidance is declared in
`evidence/defaults.yaml`; runtime limits remain typed Evidence settings. Compact
execution navigation is a tool option and does not change component selection.
The evidence catalog also accepts `compact: boolean` and `run_id: string` for
execution navigation. Full-row behavior remains the default. These arguments
filter existing authorized records and grant no additional source access.

The `improvement-comparison` owner defaults to `settings.method: measured`.
`bootstrap_resamples` and `bootstrap_seed` are configurable frozen policy fields,
protected from candidate editing; declared gain/regression thresholds retain their
existing I grants. Native batches need no manual pair manifest. See
[metric and provenance contracts](../improvement/assessment/methods/measured/README.md).

Retained-evidence proposal scope uses `optimization_grants(..., selection="all_admitted")`. Owner defaults remain available to other execution contexts. Field admission, active-mode checks and explicit exclusions still apply. A proposal grant does not establish a comparison or activation backend.

Owners with mode-dependent legal fields can declare `ConfigurationSurface.validate_grants`.
It receives normalized effective parameters and field options during offline
`validate_component_options`. Discovery uses the same check before selecting default
proposal grants. Syntax-level grant normalization alone cannot admit a field that
belongs to a different selected algorithm. The grouping owner uses this contract
to admit `batch_size` for task baselines or `similarity_weight` for contrastive
methods. Profiling instructions, limits and seeds remain protected. Use
[Grouping](../improvement/grouping/README.md) for active method defaults and
[experiment settings](../../experiments/CONFIGURATION.md#select-a-group-and-reuse-profiles)
for input grants and retries.

## Capture personal content through its owner

A retained surface may declare `capture_personal(root, parameters, existing_documents)`. Run binds
that callback to its effective enabled owner parameters and supplies the personal
content root. The callback reconciles authored sources with existing retained entries, returns
validated attributed entries, and performs no
model work or publication. Storage merges entries by protected identity and
rejects conflicts. Run does not import a concrete content scanner. Disabled
source scopes return no discovered entries. Ordinary saves retain authored
component references; source capture is an execution input.

A retained surface can also declare `prepare_inputs(parameters, owner_parameters,
workspace, personal_documents)`. The shared `prepare_content_inputs` operation
invokes active owners explicitly before assembly and binds their normalized S
values through existing component bindings. Daily Run performs this read-only
preparation outside the event loop; export and isolated materialization capture
complete values before writing. Frozen execution does not invoke live source
capture. Source callbacks do not create Providers or publish content.

Retained owners can declare protected `content_directory` and
`materialize_content(documents, read_artifact)` metadata. Explicit migration uses
these declarations to validate old content and render native source files. The
host selects physical roots, verifies source revisions and rejects conflicting
destinations. The callback returns relative file names and bytes; it performs no
publication, activation or model calls. These declarations add no configuration
fields or editing grants.

## Bind outbound network services

Use the host-provided network capabilities on the assembly context for
networked mechanisms. Keep the service ID stable and route settings in the
shared network document. See [network service integration](../../network/README.md#integrate-a-network-service).

## Admit media acquisition parameters

The H `web-fetch-tool` owner declares complete media acquisition and transport settings in
its existing defaults. Only `max_media_items` and the existing admitted fields
are editable; media transport ceilings, service choice,
action schema and resource grants remain protected. Authorized selection-limit
candidates must change actual isolated extraction and identity without changing
source files. Live web retains its response-snapshot experiment blocker. See
[Web media acquisition](../tools/web/README.md#acquire-source-images).

The H `read-tool` and `web-fetch-tool` each declare a protected
`settings.resource_max_bytes` for explicit file import and network transfer
respectively. Each defaults to 268435456 bytes and accepts 1 through 2147483648.
The image API and response cache keep their independent bounds.
The read owner admits `parameters.settings.default_preview_frames` under an
exact grant. Its default is 6 and its range is 1 through 8. It affects video
windows without explicit fps. Verify the sampled timestamps, materialized
configuration and changed identity on isolated inputs. Decoders and Session
grants are protected infrastructure. See [resource views](../tools/media/README.md).

## Configure local shell execution

The protected [local environment](../environment/README.md#extend-the-local-shell-search-path)
owns `settings.extra_path`. Bash declares its own optional `bash-tool` service in
the [shared network policy](../../network/README.md). Local assembly injects
process options outside tool arguments for synchronous and managed commands.

## Configure optional progress capabilities

See [message review](../agents/task_management/README.md#handle-new-messages-before-completion) and [single-step withdrawal](../agents/task_management/README.md#withdraw-one-explicit-step) for the existing task-management tools. Pending changes trigger review independently of the evidence interval.

[Task management](../agents/task_management/README.md) owns the H tools and state transitions. [Verification](../agents/verification/README.md) and [focused context](../context_manager/augmentation/task_context/README.md) require that owner. [Selective externalization](../context_manager/externalization/methods/selective/README.md) requires the read tool and occupies the externalization group. Each uses its registered defaults, workspace references and the shared candidate materializer.

The editable planning instructions guide retries. Custom instructions preserve the [item ID and dependency rules](../agents/task_management/README.md#correct-a-rejected-plan) in the tool schema and runtime validator.

## Bind task capabilities

[Task management](../agents/task_management/README.md) supplies a read projection and
a single review binding. [Verification](../agents/verification/README.md) declares
the conditional `task_reviewer` model role. Only `models.roles` selects its alias.
[Task context](../context_manager/augmentation/task_context/README.md) and verification
each require management and work independently of each other. Resource provenance
comes from the mounted owner. A mount does not grant completion authority.

## Configure progress reminders

[Task management](../agents/task_management/README.md) uses `settings.progress_reminder_interval` to count successful non-management tool results between progress reminders (default 12). [Task context](../context_manager/augmentation/task_context/README.md) can be selected independently. It adds no message without a task source. Task management can deliver reminders without task context.
