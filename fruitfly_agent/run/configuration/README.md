# Harness Configuration

[Up: Run](../README.md)

Store runtime selections independently of model specifications and mechanism definitions. Manage configuration drafts and resolve model choices without constructing Providers or running algorithms. Candidate-backed menus are supplied through presentation callbacks.

Daily `~/.fruitfly/config.yaml` and experiment `.fruitfly/default-config.yaml` use
one component format. Write model roles and H/S/I references using the
[component guide](../../runtime_spec/COMPONENTS.md). Unknown fields and version
markers are rejected. The public profile types are shared;
Run's loader additionally applies registered Catalog projections.

The following are resolved Python runtime values and APIs. Authored YAML uses
the component grammar linked above; it has no flat `prompt`, `execution`,
`mechanisms` or `artifact_bindings` profile fields.

| Runtime value / API | Meaning |
|---|---|
| `HarnessConfig` | Default profile and profile mapping |
| `HarnessProfile` | Model catalog/profile, prompt, execution limits, artifact bindings, and mechanism selections |
| `execution` | Declared turn/tool/recovery limits and nested tool scheduling; see [shared fields](../../runtime_spec/README.md#record-host-execution-conditions) |
| `execution.max_tool_calls_per_turn` | Nonnegative integer, default 512 per daily outer turn; Improvement trials remove this count cap; 0 prevents tool attempts |
| `prompt` | Optional; `assistant-default` or a text artifact ID |
| `artifact_bindings` | Named slots declared by enabled consumers |
| `load_harness_config(path)` | Parse and validate configuration. |
| `save_harness_config(path, config)` | Atomically replace the file. |
| Default location | `~/.fruitfly/config.yaml` |

Use [model setup](MODELS.md) for account and catalog fields. Relative catalog paths resolve from the declaring file. See the [file selection rules](../../../CONFIGURATION.md#files-and-precedence).

The daily CLI discovers `~/.fruitfly/config.yaml`. Project configuration, model
catalogs and secrets do not bootstrap or override personal settings. Explicit
configuration inputs remain separate. Credentials are read from `secrets.env` beside
the selected settings file, with the process environment taking precedence.
Daily sessions and immutable artifacts live under
`~/.fruitfly/projects/<project-id>/`. SSH workspaces have independent verified
identities. Project memory Markdown stays in the project directory.

The personal baseline and daily profile can share a catalog. A study created
with `fruitfly-agent-lab init` has its own workspace catalog. Initialization
preserves existing regular catalogs and secrets. Each system profile selects
aliases through `models.roles`.

Unknown fields raise `ValueError`. Catalog validates mechanism IDs and parameters. Store key variable names in model specifications and key values in the environment; keep secret values outside YAML. Short prompt text is supported in component block scalars.

`snapshot().ready` includes main model credentials, including staged credentials,
and registered mechanism requirements. It remains an offline view; Run uses it to
enable Start or focus Configure in the offline startup panel without asking the
terminal to inspect Providers or Catalog. Saving in the shared editor returns to
the panel without connecting resources. Malformed harness files report their
source path and remain untouched. Invalid model catalogs keep the offline startup
panel available, including before the first harness save. Opening the model menu
reports the error and returns to configuration without writing the damaged file.
Repair that file, then reopen the menu to read it again.

## Files and ownership

| Operation | Owner |
|---|---|
| Route an edit and retain the draft | [Controller](controller.py) and [draft](draft.py) |
| Resolve conflicts and dependencies before staging a selection | [Selection](selection.py) |
| Resolve model access and report readiness | [Snapshot](snapshot.py) and [validation](validation.py) |
| Discover route targets and display services | [Network](network.py) |
| Prepare a commit and guard concurrent writes | [Planning](planning.py) and [persistence](persistence.py) |
| Record newly published source identities | [Publication](publication.py) |


**Restore default configuration** stages default harness settings in the current
daily profile while retaining its model selection and pending credentials. Save
persists the draft without changing the active runtime; reset discards it.
Application owns explicit application through Session recovery. Defaults are loaded from an
injected workspace path, validated before staging and never edited by this operation.
Missing or invalid defaults leave the draft unchanged. Explicitly selected default
files retain a read-only controller. See the
[configuration reference](../../../CONFIGURATION.md#restore-default-configuration).

For an active conversation, `prepare_application(environment)` freezes assembly
inputs and returns a `PreparedConfiguration` with the selected profile, model
specifications, private environment and commit callback. It writes nothing.
The host prepares a runtime from those inputs and invokes commit only after
startup succeeds. Commit guards prepared files against concurrent changes,
restores ordinary failed writes and activation failures, and accepts the draft
only after success. Pending models and credentials use the same boundary; failed
application retains them for retry. The terminal does not call `save()` in this
flow. Startup and explicit offline callers use `save()` with the same file preparation
and commit path. Only application supplies a runtime activation callback.

Restoration preserves daily model bindings and restores registered H/S/I content.
Execution conditions remain host-owned, outside file-edit and menu surfaces.
Independent experiment phase times are declared in experiment files.

| File | Responsibility |
|---|---|
| [component_files.py](component_files.py) | Prepare component files and preserve references for ordinary saves |
| [profile.py](profile.py) | Shared profile types and registered loading/saving |
| [inspection.py](inspection.py) | Offline effective values, model aliases and source documents |
| [export.py](export.py) | Explicit selected-profile export to a new complete component bundle |
| [scaffolding.py](scaffolding.py) | Shared installed H/S/I templates for daily and experiment setup |
| [controller.py](controller.py) | Draft selection, edits, save/reset, and public profile operations |
| [operations.py](operations.py) | Narrow binding/profile edit contracts for host consumers |
| [resolution.py](resolution.py) | Workspace/profile discovery and model catalog resolution |
| [views.py](views.py) | Mechanism and prompt menu projections |
| [model_setup.py](model_setup.py) | Stage models and credentials through profile callbacks |
| [model_catalog.py](model_catalog.py) | Order model fields with transport last. `media_conversion_report(text)` returns an offline diff of legacy capability flags and proposed encodings without writing files. Verify endpoint support before applying changes. |
| [mechanism_setup.py](mechanism_setup.py) | Project registered forms, check setup readiness, stage parameters and enable selections |
| [credentials.py](credentials.py) | Shared secret draft, variable validation and comment-preserving secret-file payloads |
| [persistence.py](persistence.py) | Atomic byte writes for configuration operations |

`profile()`, `stage_profile()`, and `changed` expose draft operations without allowing other services to access private fields. Model setup receives these callbacks and a configuration path. It writes only on save, preserves unrelated content, rolls back ordinary failures, and updates the secret environment after success. No model requests occur during configuration.

`RunModelSetup.options()` projects the Provider-owned service table and generic fields;
`defaults(option_id, values)` projects non-secret request/transport defaults for
review. `stage()` uses the same Provider builder, so confirmation and saved values
agree. Endpoint metadata stays in Providers; this host owns persistence.
The injected Provider registry intersects registered protocols with service rules
through `field()`. Setup selects service, then protocol, then model fields; SDK is
resolved automatically and shown read-only. `field()` refreshes addresses and
credential variable defaults. Only harness-required capabilities are fixed.
The parameters JSON field defaults to service behavior and validates explicit edits
before credentials; `{}` explicitly selects server defaults. Stage validates
the pair before any write. Registering another protocol updates custom choices
without a terminal change or a model request. Multiple SDKs require an explicit
default registration. The stored YAML fields remain unchanged.

Model fields use Providers' shared setup order. Saving an addition reorders old
and new entries with transport last, preserving authored values, comments and
unrelated root content. Reordering checks YAML semantic equality before writes;
ordinary save failure restores the exact original bytes and retains the draft.

Mechanism setup consumes generic Catalog metadata and profile/enable callbacks;
it contains no backend-specific branches. It checks required settings and named
credentials in configuration snapshots and before applying the selected profile.
Missing runtime setup does not prevent an offline save. Catalog validation still
rejects invalid component parameters in every profile. Model and mechanism
forms share `CredentialDraft`; the existing model/configuration save transaction
writes all staged credentials together, rolls back ordinary failures, and updates
the host secret environment only after success. Reset discards the complete
shared draft. Credential values never enter snapshots, review or harness YAML.

Mechanisms with a Catalog credential declaration show each required variable's
set/missing status in their effects. Enabled missing credentials also appear in
snapshot warnings. This is an offline projection; values stay in `CredentialDraft`.
Web tools expose **Set up…** forms for hidden API keys. `form`, `validate_field`
and `validate_credential` accept optional pending non-secret values; credential
requirements use the service and variable selected in that form. Direct fetch
requires no key. Staging and saving reuse the shared credential transaction, with
no backend-specific host branches. Runtime assembly requires declared credentials.

The public `RunConfigurationController` in [Run](../README.md) composes this controller with candidate-backed prompt presentation. The configuration implementation receives an artifact store and optional prompt-choice callback; it does not discover candidate paths or depend on runtime preparation. Default workspace paths and environment precedence are documented in the configuration reference below. Improvement uses separate typed per-job contracts for components, generators, materials and allocations. The hidden `component-improvement` registration supplies shared editor defaults. Object mechanisms own their artifact slots and validation.

| Reference | Purpose |
|---|---|
| [Configuration reference](../../../CONFIGURATION.md) | File locations, environment variables, and selection behavior |
| [Catalog](../../lab/catalog/README.md) | Mechanism declarations and validation |
| [Run](../README.md) | Artifact resolution and actual runtime identity |

```bash
.venv/bin/python -m unittest tests.run.test_profiles.HarnessProfileTest tests.run.test_configuration.HarnessSelectionTest -v
```

## Inspect and export a system

```bash
.venv/bin/python -m fruitfly_agent.run.configuration.inspection --config .fruitfly/default-config.yaml
# Preview only; replace paths with your own source and an absent output directory.
.venv/bin/python -m fruitfly_agent.run.configuration.export --config ~/.fruitfly/config.yaml --output /tmp/fruitfly-config-export
# Write the reviewed selected profile and frozen model/component content.
.venv/bin/python -m fruitfly_agent.run.configuration.export --config ~/.fruitfly/config.yaml --output /tmp/fruitfly-config-export --apply
```

These operations create no Providers or Sessions and make no requests. Inspection
shows catalog aliases separately from API model IDs and does not print credentials.
Export writes a new directory and refuses existing destinations. `--profile`
selects a profile; omitted selects the source default. `--cwd` supplies the source
workspace for persisted artifact lookup when needed. Export includes the complete
nonempty [project instructions](../README.md#use-local-project-instructions)
even if the daily prompt only includes an excerpt. External environment paths,
stateful sources and services retain their owner's requirements; export does not
create a portable container or restore a Session.

Candidate and Eval builders use Catalog's public `materialize_system` and
`bind_component_changes` ports. Generated candidates contain ordinary configs,
frozen catalogs and exact text bindings. File references are retained on ordinary
save when unchanged; explicit documents are saved in workspace component files. Existing file positions
are retained when edited. Conflicting writers and concurrent source changes fail.
Component files are committed before the main references and rolled back on failure.

Follow [the configuration tree](../../../CONFIGURATION.md#navigate-the-configuration-tree)
for syntax, registration and experiment grants; this guide owns persistence and
application behavior.

Daily saves preserve default intent through the shared component exporter.
`{default: true}` remains symbolic; explicit values remain explicit even when
equal to a default. Disabling a tool removes it from the derived directory and
usage resources while retaining the policy. Freeze/export uses complete typed
values and exact bindings rather than ordinary save semantics.

Configuration inspection also lists owner-declared model requirements: purpose,
active condition, selected alias, explicit fallback and lazy status. It creates
no model clients. Active bindings without an allowed fallback fail before runtime assembly; inactive
conditional roles do not add execution dependencies. See
[Catalog role admission](../../lab/catalog/README.md#declare-auxiliary-model-dependencies).

## Check loaded sources

An interactive load can show valid profiles alongside diagnostics for
unavailable profiles. Start uses the selected profile and its actual sources.
Saving requires a complete system document. Repair a damaged source and reload
before publishing changes.

Inspection reports each component's H/S/I role, default/explicit source kind,
normalized parameter hash and package or authored origin. The active manifest's
`harness.configuration_sources` records the loaded view;
`harness.tool_contracts` records usage/schema fingerprints. These receipts do not
snapshot executable source or prove quality.

Default-package changes invalidate stale preparation and commit. Reload
configuration, then start or apply a fresh runtime. Python source changes require
a new process. Ordinary saving does not rewrite the active runtime. Skill
catalogs and their readable text resources share one runtime snapshot.
Initialization creates `default-config.yaml` and models, without a components tree.
Custom file references remain supported when independent maintenance is useful.

## Select account-backed models

[connections.py](connections.py) projects Provider-owned connection definitions,
stages selected model/connection references and retains guarded source bytes.
`RunModelSetup.connections` exposes the shared account and model-picker service.
Account authorization is stored independently; discarding model drafts does not
revoke it. API and subscription entries share the model catalog referenced by
top-level `models.file`. Profiles bind aliases through `models.roles`.
An unresolved executor can be saved and blocks Start until a model is chosen.
Explicit executor bindings across profiles must reference valid aliases. Saves
preserve unrelated catalog entries and check source files for concurrent edits.
An empty `connections: {}` mapping accepts the first saved connection. Saving
expands it to block YAML and preserves inline comments and unrelated metadata.
Reviewed updates replace only selected model value nodes. Runtime preparation
consumes fully resolved non-secret model values through the same assembly path.
See [Connections](../../providers/connections/README.md) for syntax and effects.

Connection staging receives a `ModelConnectionDraft` with explicit queries,
validation and staging capabilities. It does not retain the model setup service.
The setup owner publishes credential-store selection to its Provider registry.

## Consolidate declared model catalogs

Use the offline consolidation command to preview a single catalog for profiles
that share the same sources:

```bash
.venv/bin/python -m fruitfly_agent.run.configuration.conversion --config ~/.fruitfly/config.yaml
```

Add `--apply` to write `models.unified.yaml`, back up the system document,
and update the shared `models.file` reference. The original catalogs remain available. The
conversion compares resolved model specifications before publishing and
rejects conflicting catalog scopes. It loads no credentials.

Offline inspection lists changed instruction field names, declared tools and required credential variable names in diagnostics. It does not read secret values or test credentials.

Pass `--check-command NAME` up to 32 times to inspect the invoking host's PATH.
The check never runs the executable. Remote execution environments, configured
shell extensions and command health require separate verification.
