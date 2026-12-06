# Run

[Up: Runtime Architecture](../README.md)

Assemble the default runtime from configuration, Providers, Lab, and Interactive. Run is the composition root; other runtime layers do not depend on it.

## Start from the CLI

```bash
.venv/bin/python -m fruitfly_agent --help
.venv/bin/python -m fruitfly_agent
.venv/bin/python -m fruitfly_agent "Summarize the Python files in this directory."
.venv/bin/python -m fruitfly_agent --resume
.venv/bin/python -m fruitfly_agent --configure
```

Real tasks call the configured model service and may incur charges. See [Getting started](../../GETTING_STARTED.md) for installation and [Terminal](../interactive/terminal/README.md) for interaction.

Interactive launches open an [offline startup panel](../interactive/terminal/features/startup/README.md)
with Start session, Configure and Exit. The panel describes selected configuration,
not connection health. It constructs no Providers, starts no external tool services
and makes no SSH requests. Incomplete configuration focuses Configure. The shared
`/config` editor offers **Save and return**, Continue or Discard before startup;
saving does not start resources. Browsing or exiting the panel creates no Session
and does not save synthesized defaults. Explicit Start saves a complete synthesized
baseline when needed, then asks Application to prepare, start and activate resources.

Startup failures and Ctrl+C cancellation return to the panel after cleanup;
cleanup failure exits with an error. Each retry creates a fresh Application.
No automatic environment fallback occurs. Failed attempts can leave empty Session
files but append no activated runtime snapshot. Malformed configuration reports
its path without overwrite; raw YAML repair is outside this menu.

`--configure` opens configuration first, then returns to the panel, and can precede `--resume`.
It rejects task text and image-only task input. Existing task arguments remain
unchanged. **Restore default configuration** stages default harness settings while
preserving the daily model and credentials. Application can apply changes to the
current conversation while idle. Default files are edited manually; Eval uses
their complete profile. See [restoration](../../CONFIGURATION.md#restore-default-configuration).

| Resume entry | Behavior |
|---|---|
| `--resume` | Resume the latest non-empty session at startup, subject to full runtime validation. |
| `--resume --session PATH` | Select the startup session explicitly. |
| `/resume` / `/resume PATH` | Choose or switch a session from an idle terminal. |
| `"TASK" --resume [--session PATH]` | Execute one new task with saved context; historical chat is not printed. Model requests may incur charges. |

Interactive recovery displays original saved conversation through the same history component for both entry points. Startup selects the latest available non-empty session in the workspace. The picker shows unavailable files with reasons. Both paths use the selected current configuration and continue the original file without tool/model replay.

## Use local project instructions

The interactive and single-task CLI read `AGENTS.md` from the actual local
working directory before constructing the runtime. With `--cwd`, this is the
selected directory. The filename matches exactly, including case. Empty files
are ignored. Present files must be regular UTF-8 files of at most 32 KiB.
FruitFlyAgent includes their contents in the request and stores the source
hash in the runtime manifest. An explicit resume reads the current file.
Runtime replacement within the same conversation reuses the captured source.

## Submit images

The selected model must declare `capabilities.vision: true`. Image submission
invokes the configured model and may incur charges. These commands use placeholder
paths to existing PNG/JPEG/GIF/WebP files:

```bash
fruitfly-agent --image ./chart.png "Explain this chart"
fruitfly-agent --image ./before.png --image ./after.png "Compare these images"
fruitfly-agent --image ./chart.png
```

`--image` can repeat and works with an optional task or resumed conversation.
Image-only input is a single task, not interactive startup. Paths resolve from
`--cwd` on the local host, independent of SSH tool execution. Each image is read
with a 10 MiB bound and container checks; full pixel decoding is not performed.
PNG dimensions are limited to 40 megapixels. At most eight images and 32 MiB may
be submitted together. BMP, audio/video and implicit format conversion are not
supported. In chat use [composer image input](../interactive/terminal/README.md#attach-local-images).

Run stores selected images and image tool outputs as immutable resources in
`.fruitfly/artifacts/`, with Session grants recording their IDs, origin, type and
size. Original inline image messages remain readable. Recovery validates granted
resource hashes before startup. `write(path, resource_id=...)` saves a granted resource ID
to the selected local or SSH environment through normal file-write permissions;
enable it in `/config`. See [Tools](../lab/tools/README.md#save-a-media-resource).

Embeddings use `application.load_attachment(path)` and submit a list containing
Core `TextBlock` and `ImageBlock` values. Queueing freezes the list; files are not
read again at execution. No service capability is inferred from the model name.

## Modules and ownership

| Module | Owns | Limits |
|---|---|---|
| [Configuration](configuration/README.md) | YAML, drafts, selection, model setup, and save/reset | No Provider construction or search |
| [Runtime](runtime/README.md) | Assembly, manifest, preparation, recovery, and permission bindings | Application owns lifecycle and switching |
| [Storage](storage/README.md) | Text artifacts, candidate records, result exports, retention | No quality decisions or activation |
| [Improvement host](improvement/README.md) | Search jobs, candidate rules, evolution capabilities, startup choices | Lab owns algorithms and the RSI state machine |
| [Adapters](adapters/README.md) | Interactive views and capability adapters | No algorithm-specific decisions |

[application.py](application.py) is the composition root. `RunApplicationFactory` constructs services, owns active runtime bindings, and delegates operations. Search services own preview receipts, startup services own choice receipts, and configuration owns its draft. Services use injected queries and operations instead of receiving the Factory or inspecting private fields.

## Public composition entries

| Entry | Responsibility |
|---|---|
| [__init__.py](__init__.py) | Stable Run exports |
| [cli.py](cli.py) | Startup arguments, frontend connection, and process exit |
| [startup.py](startup.py) | Offline panel projection using owner-declared execution descriptions |
| [application.py](application.py) | RuntimeFactory interface and concrete service composition |
| [assembly.py](runtime/assembly.py) | Public assembly/manifest/prompt-resolution exports |
| [profiles.py](profiles.py) | Configuration controller composed with candidate-backed prompt views |
| [evolution.py](evolution.py) | Bind Application and storage operations to the evolution host |
| [startup_versions.py](improvement/startup_versions.py) | Public startup-selection composition entry |

Composition entries delegate to one owning implementation. Internal consumers import the owning module. Run consumes public [Catalog](../lab/catalog/README.md) and [Improvement](../lab/improvement/README.md) contracts; it does not implement search, scoring, or concrete algorithm branches.

`RunApplicationFactory(tool_service_startup_approval=...)` optionally supplies an
async host approval callback for enabled external tool processes. Absence denies
startup. Generic Catalog preparation freezes declarations before `build_runtime`;
tool-call approval remains independent. See [MCP tools](../lab/mcp/README.md).

## Text artifacts

Store and verify immutable text without assembling a runtime or calling a model:

```python
from pathlib import Path
from fruitfly_agent.run import DataArtifactStore

workspace = Path.cwd()
store = DataArtifactStore(workspace / ".fruitfly" / "artifacts")
artifact = store.put_text("A retained text resource.")
assert store.read_text(artifact.artifact_id) == "A retained text resource."
```

An artifact alone changes no component. Use its registered owner's current
configuration surface to bind executable content. Skill descriptions and bodies
belong to [S libraries](../lab/context_manager/augmentation/skills/README.md),
while catalog guidance belongs to H.

| Binding | Behavior |
|---|---|
| `profile.prompt` | Built-in or content-addressed base prompt |
| `profile.artifact_bindings` | Declared named text slots |
| Constructor bindings | Fixed overrides; conflicting candidate activation is rejected. |
| Artifact contents | Plaintext trusted model context; keep secrets out. |
| Lifetime | Deleting referenced contents prevents recovery; unowned hand-created artifacts are not swept. |

Assembly occurs at `RunApplicationFactory.open()` or `Application.start()`. See the [offline Application example](../../examples/extensions/README.md) for complete execution.

## Recovery

[runtime/recovery.py](runtime/recovery.py) owns discovery and manifest checks. The existing exports from `run.application` remain available.

| Concern | Rule |
|---|---|
| RuntimeManifest | Schema 6 records assembled model/transport, mechanisms, prompt, artifacts, execution limits and current permissions. |
| History validation | Validate each saved manifest against its own digest and validate messages/projections. Known schema 3/4/5/6 contents remain readable; missing newer fields are not fabricated. |
| Configuration changes | Model/profile names, transport, prompts, permissions, and mechanism changes do not by themselves block continuation. Use the selected current configuration. |
| Environment recording | Append a complete snapshot after startup succeeds when the environment changes. Runs belong to the most recent preceding snapshot; original records remain intact. |
| Context changes | Rebuild the projection from canonical messages when mechanisms change; record it atomically with the environment snapshot. This does not count as a compaction. |
| Required material | Validate current artifact bindings and selected components' RecoveryValidator dependencies. Unused historical bindings do not force restoration. |
| Permissions | Apply current host policy with a fresh approval service. Historical grants are never replayed. |
| Failure | Corrupt data, writer locks, invalid current configuration, or unavailable required dependencies reject recovery with a reason. Failed startup does not append a runtime snapshot. |
| Activation | Improvement/RSI parent identity checks remain enforced to prevent stale activation. |
| State | Restore stored conversation/projections and explicit supported dependencies; no arbitrary heap restoration or paid-call replay. |

Canonical data and record semantics belong to [Session](../core/session/README.md). Configuration format belongs to [Harness configuration](configuration/README.md).

## Candidate jobs

[improvement/execution_host.py](improvement/execution_host.py) owns preview receipts and uses public stage factories, components, task, storage and active-version queries. The Factory retains active bindings and exposes the public host methods.

| Step | Run's responsibility |
|---|---|
| Preview | Bind one-use token to target, direction, task material, and parent manifest. |
| Start | Recheck source identity before model work, then freeze the job. |
| Execute | Run the injected `WorkflowController` through public stage contracts. |
| Save | Persist the preferred complete proposal, artifacts, task identity, and evidence. |
| Review | Map results to Interactive sections without parsing strategy-specific logs. |
| Activate | Prepare a separate handle; commit host references only after successful startup. |
| Retain | Protect configuration, Session, candidate-parent, and RSI references. |

The terminal retains a small explicit-material entry and scoped run history.
The independent [experiment CLI](../experiments/README.md) owns file-based experiment
assembly. Submitted jobs receive summaries even when cancelled before execution
or completed without a candidate; reports retain usage, stopping reasons and
verified journal references. History protects referenced candidates without
relaxing activation checks.

Component and generator views declare capability availability. Typed workflow requests select materials, component scope, generator and independent phase times. Adding an implementation does not add algorithm branches to Run or the terminal.

Task selection does not change runtime configuration. Lab owns pack parsing and training edits. Readable `latest.txt` exports are not runtime inputs. Failed replacement retains the active runtime; external writes and effects do not automatically roll back. See [Improvement results](../lab/improvement/README.md#select-editable-surfaces).

## Explicit text evolution

`run.improvement.evolution.RunEvolutionHost` remains a generic adapter over
explicitly injected proposal, verification and activation capabilities. It has no
automatic Improvement composition. Independent stages and research configuration
do not authorize adoption. See [RSI](../rsi/README.md) for its generic contracts.


## Bind host permission policy

[runtime/permissions.py](runtime/permissions.py) constructs the standard file policy and minimal process environment. `build_runtime(..., permission_policy=None)` and `RunApplicationFactory(..., permission_policy=None)` accept an optional host-owned `PermissionPolicy`, exported by Lab Catalog. Its workspace must match the runtime workspace. Defaults allow ordinary workspace reads/writes, protect known credentials, and require confirmation for external paths and local execution.

After Lab installation, Run applies the policy to the final config and environment. It creates a fresh Interactive authorization service, binds it to Session frontend events, and protects the active Session file from tool writes. The normalized effective policy enters `RuntimeManifest.permissions` as a record of the active environment. Recovery uses current policy even when the historical policy differs or is absent. The current Session path is an additional per-handle protection, not part of reusable policy identity.

The optional [SSH environment](../lab/environment/methods/remote/README.md) supplies remote
path authorization and records `ssh-permissions-v1` instead of local file roots.
Remote execution prompts identify the server and port. Local extra roots and
Session protections do not become remote path rules; SSH account/password values
use the same host secret resolver as API keys and never enter runtime identity.

Host constructor parameters select additional roots and protection paths; there
is no user permission-settings file or menu. Model-edited profiles cannot expand
scope. The standard strategy supplies a minimal child-process environment.

`PermissionPolicy.unrestricted(workspace)` constructs the alternative strategy.
Assembly calls `prepare_environment` and `bind` on the injected policy. This
strategy keeps the backend unwrapped, explicitly allows tool authorization and
preserves the task environment. It does not apply application credential/Session
protections or invoke backend permission adapters. Its identity is recorded in
`RuntimeManifest.permissions`; the ordinary guarded strategy remains the default.
Selection occurs once at launch, with no benchmark branches in tools or Core.
See [host execution](../../CONFIGURATION.md#host-execution-policies).

Authorization audit entries contain call/tool identity, operation, outcome, and reason; they omit command/code contents, key values, and approval caches. Host policy must name additional credential files it uses. RuntimeManifest identities describe policy settings, not OS isolation or plugin source verification.

## Start component improvement

Use explicit task materials with an injected backend. Improvement and RSI
use the independent [experiment CLI](../experiments/README.md), which also composes
optional [Eval](../../fruitfly_eval/README.md) through public services. Run itself does not
import Eval. See [Improvement](../lab/improvement/README.md).

`--approve-tools` answers ordinary confirmations for a fresh headless task while
keeping protected checks. `--unrestricted` selects the unrestricted strategy for
a fresh headless task in an externally isolated environment. Both reject
interactive/resumed launches and cannot be combined. Eval uses `--unrestricted`
inside Harbor containers. Neither flag is an Agent configuration field.

[Extension hosting](extensions/README.md) loads explicit developer sources and prepares idle replacements.

Registered default parameter documents remain in Lab. [Configuration](configuration/README.md) preserves H/S/I references on ordinary saves and freezes complete text/numeric values for trials. Runtime manifests retain stable component-source kinds/content hashes and tool-contract hashes; filesystem origin paths stay in offline inspection so saving and restarting does not change an otherwise identical runtime identity.

## Host retained state

The default interactive profile exposes [memory](../lab/context_manager/augmentation/memory/methods/file_memory/README.md)
and [Skill libraries](../lab/context_manager/augmentation/skills/README.md) through
`/memory` and `/skills`. Memory maintenance is automatically scheduled at idle
boundaries when enabled. `/memory run` offers the same owner-validated operation
below thresholds; `/memory run OPERATION` resumes one authorized batch by identity.
`/memory retry OPERATION` authorizes and immediately resumes an uncertain batch, with
model activity delivered through the normal interactive stream. Unresolved batches
block automatic upkeep. New foreground submissions can run alongside maintenance. Memory
uses the current workspace root `.fruitfly` by default; `RunApplicationFactory(user_root=...)` injects
a shared root for multiple workspaces, embedded hosts and tests. All workspaces
using that root share memory independently of configuration/profile identity. Other retained collections keep
their owner-declared workspace scope. Validated maintenance publishes content and
progress atomically, then sessions refresh before a later task. Human
batch adoption prepares a new runtime against the same Session and commits only
on successful activation. Independently verified S candidates use ordinary
Improvement publication and exact resource checks.

`RunApplicationFactory(retained_state_enabled=False)` disables mutable user and workspace
retained-state overlays and maintenance services. The one-shot CLI selects this
host mode. Frozen component documents still load through ordinary assembly, so
isolated tasks consume their declared initial S without learning from other tasks.
A configuration file's location alone does not select this isolation policy.

## Configure models interactively

Run exposes an optional `configuration.model_setup` service to the terminal.
Model additions and hidden credentials stay in memory until configuration save;
reset discards them. The factory's secret environment is updated after successful
save. Explicit configuration application or a later start uses the model without
restarting. See [Configuration](../../CONFIGURATION.md) and
[Providers](../providers/README.md).

Clipboard selection uses the same image validation and frozen submission as file
selection. It reads the clipboard of the CLI host, not a remote tool environment.
Missing platform clipboard support leaves explicit local path input available.

## Select daily or frozen inputs

Daily startup discovers only `~/.fruitfly/config.yaml`, its declared catalogs and
sibling `secrets.env`. Project catalogs and secret files are not bootstrap inputs.
Explicit daily `--config` files must reside inside `~/.fruitfly`. A new headless
task can instead use `--system-bundle DIR`, containing `config.yaml` and its
complete declared material. This conflicts with `--config` and resume. Frozen
input selection is independent of `--unrestricted`, which only selects execution
permissions. Frozen execution has no personal retained-content overlay.

## Acquire and save source images

Enable the existing web-fetch component, list source-page candidates,
then download the selected image. Read its returned scoped path for visual input
and write its granted ID to an authorized file. The original bytes are retained
for recovery; a successful download does not establish subject correctness. See
[Web media acquisition](../lab/tools/web/README.md#acquire-source-images).
