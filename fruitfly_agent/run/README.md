# Run

[Up: Runtime Architecture](../README.md)

[Start](#start-from-the-cli) · [Configure](#configure-models-interactively) · [Recover](#recovery) · [Permissions](#bind-host-permission-policy) · [Candidates](#candidate-jobs) · [Modules](#modules-and-ownership)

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

Interactive launches with complete configuration start one connection attempt
when both stdin and stdout are terminals, unless `--configure` is supplied.
Startup may connect SSH and request external-service startup approval, but sends
no inference request. Failure or cancellation disables automatic startup for
that invocation. Incomplete configuration and redirected streams open the
[offline startup panel](../interactive/terminal/features/startup/README.md).
The panel describes selected configuration, not connection health. Browsing it
constructs no Providers, starts no external services, makes no SSH requests and
creates no Session. The shared `/config` editor offers **Save and return**,
Continue or Discard; saving does not start resources. An automatic or explicit
start saves a complete synthesized baseline when needed, then asks Application
to prepare, start and activate resources.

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
are ignored. Use a regular UTF-8 file. Local and SSH source capture allow
up to 10 MiB per file. Invalid UTF-8 anywhere in the file fails capture.

By default the prompt includes up to 32 KiB (32,768 bytes) of source text.
Longer guidance allows startup with a warning. The excerpt ends at a paragraph
break, falling back to a line break or complete UTF-8 character. The CLI and
model receive the included and omitted byte counts. The model also receives
the zero-based character offset to continue with `read` when permitted.
This reads the current workspace file. Put essential instructions near the beginning.

| Launch option | Effect |
|---|---|
| `--project-instructions-bytes 65536` | Allow 64 KiB of source text for this launch. The range is 1 to 10,485,760 bytes. The truncation notice is additional. |
| `--strict-project-instructions` | Stop before model use if the full text exceeds the selected budget. |

The options apply to daily launches, including `--resume`. They do not enable
workspace discovery for `--system-bundle`. The artifact store retains the full
source. The runtime manifest records its hash and, for a truncated prompt,
the notice and prompt hash. Explicit resume reads the current file.
Runtime replacement within the same conversation reuses the captured source.
Keep secrets out of the entire file, including content beyond the budget.

## Submit images

The selected model must declare `capabilities.input_modalities: [text, image]`. Image submission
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
be submitted together. Use `--attach` for local media. Each option keeps its position in the attachment list.
`--image` accepts images only. This example uses placeholder paths and sends
content to the configured endpoint, which may incur charges.

```bash
fruitfly-agent --attach meeting.m4a --image chart.png --attach demo.mp4 "Compare these files"
```

Declare each input in the [model catalog](../providers/PROVIDER_GUIDE.md#send-audio-from-file-reads).
The optional media extra is required for MP4 and compressed audio. Use
[timed reads](../lab/tools/media/README.md) for long recordings. In chat use
[composer input](../interactive/terminal/README.md#attach-local-images).

Run stores selected images and image tool outputs as immutable resources in
`.fruitfly/artifacts/`, with Session grants recording their IDs, origin, type and
size. The directory is `state_root/artifacts` when an explicit state root is given,
then `FRUITFLY_ARTIFACT_DIR`, then an `artifacts/` directory beside the selected
configured file, and otherwise `.fruitfly/artifacts/`. Original inline image
messages remain readable. Recovery validates granted resource hashes before
startup. `write(path, resource_id=...)` saves a granted resource ID
to the selected local or SSH environment through normal file-write permissions;
enable it in `/config`. See [Tools](../lab/tools/README.md#save-a-media-resource).

Embeddings use `application.load_attachment(path)` and submit a list containing
Core `TextBlock` and `ImageBlock` values. Queueing freezes the list; files are not
read again at execution. No service capability is inferred from the model name.

## Modules and ownership

| Module | Owns | Limits |
|---|---|---|
| [Configuration](configuration/README.md) | YAML, drafts, selection, model setup, and save/reset | No Provider construction or search |
| [Interaction host](interaction_host/README.md) | One frozen Session with externally owned tools | Private inherited socket only |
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
| RuntimeManifest | Check the [recorded schema and service declarations](runtime/README.md#validate-a-runtime-manifest). |
| History validation | Check every manifest digest, canonical message and committed projection. |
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

The [execution host](improvement/execution_host.py) prepares material for one
registered backend. The [research service](improvement/service.py) dispatches
each selected stage through the public controller.

| Task | What Run checks |
|---|---|
| Prepare execution | Resolve the component grant, material, implementation and parent identity. Consume the preview once. |
| Execute a batch | Check source identity and candidate scope before calling the registered backend. |
| Inspect results | Read the scoped history, stored evidence and [research reports](improvement/README.md). |
| Publish a candidate | Require independent verification before creating a persistent record. |
| Activate | Recheck the version and resources. Commit references only after successful startup. |

Use the [experiment CLI](../experiments/README.md) for file-based studies.
Selecting an exported proposal for another trial leaves the active runtime
unchanged. A failed replacement retains the active runtime. External effects can
survive a failed attempt. See [Improvement grants](../lab/improvement/README.md#select-editable-surfaces).

## Explicit text evolution

`run.improvement.evolution.RunEvolutionHost` remains a generic adapter over
explicitly injected proposal, verification and activation capabilities. It has no
automatic Improvement composition. Independent stages and research configuration
do not authorize adoption. See [RSI](../rsi/README.md) for its generic contracts.


## Bind host permission policy

[Runtime permissions](runtime/permissions.py) bind the host policy to the
assembled environment. Its workspace must match the runtime. The default
protects known credentials and the active Session, allows ordinary workspace
file operations and requests approval for external paths and execution.

| Mode | Effect |
|---|---|
| Default | Bind a fresh authorization service and a minimal process environment. |
| `--approve-tools` | Answer ordinary confirmations automatically while keeping protected checks. |
| `--unrestricted` | Preserve the task environment and allow tools without application credential or Session safeguards. Use only in an externally isolated environment. |

The two flags are mutually exclusive and require a fresh headless task.
The [SSH environment](../lab/environment/methods/remote/README.md) supplies
remote path rules and names the remote endpoint in prompts. Local extra roots
and Session protections do not apply to remote paths.

Embedded hosts pass `permission_policy` to `RunApplicationFactory` or
`build_runtime`. They must declare additional protected credential files.
The manifest records the effective policy. Audit entries omit command contents,
credentials and approval caches. Recovery uses current permissions. See
[host execution](../../CONFIGURATION.md#host-execution-policies).

## Start component improvement

Use [explicit study inputs](../experiments/README.md) with a registered task
backend. The outer CLI also composes optional [Eval](../../fruitfly_eval/README.md).
[Extension hosting](extensions/README.md) prepares replacements while idle.
[Configuration](configuration/README.md) preserves H/S/I references on ordinary
saves and freezes effective values for trials. Runtime identity includes source
kinds, content hashes and tool contracts. Local origin paths remain available
through offline inspection.

## Host retained state

The default interactive profile exposes [memory](../lab/context_manager/augmentation/memory/methods/file_memory/README.md)
and [Skill libraries](../lab/context_manager/augmentation/skills/README.md) through
`/memory` and `/skills`. Memory maintenance is automatically scheduled at idle
boundaries when enabled. `/memory run` offers the same owner-validated operation
below thresholds; `/memory run OPERATION` resumes one authorized batch by identity.
`/memory retry OPERATION` authorizes and immediately resumes an uncertain batch, with
model activity delivered through the normal interactive stream. Unresolved batches
block automatic upkeep. New foreground submissions can run alongside maintenance. The daily CLI
keeps project memory Markdown under `.fruitfly/memory/` and host state in the
[project-specific store](storage/README.md). Embedded hosts can supply a shared
`RunApplicationFactory(user_root=...)` for user-scoped memory. Other retained
collections follow the scope declared by their owner. Validated maintenance publishes content and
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
