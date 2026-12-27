# Configuration

[Up: FruitFlyAgent](README.md) · [First session](GETTING_STARTED.md) · [Templates](examples/configuration/README.md)

Run `fruitfly-agent --configure` for setup or use `/config` while idle.
For daily use, start in **`~/.fruitfly/`**. A project can have its own
`.fruitfly/` directory for research and local content. The daily CLI does
not discover model settings or secrets there.

## Navigate the configuration tree

| I want to… | Open |
|---|---|
| Find a file or set a credential | [File selection](#files-and-precedence) · [Environment variables](#environment-variables) |
| Set up model access | [API models](#configure-a-model) · [Subscriptions](#connect-a-subscription-plan) · [Routing](#route-model-requests) |
| Apply changes safely | [Apply a draft](#apply-settings-to-the-current-conversation) · [Restore defaults](#restore-default-configuration) |
| Select tools or context | [Component choices](#select-a-prompt-or-mechanism) · [MCP](#connect-mcp-tools) · [Permissions](#host-execution-policies) |
| Edit the system YAML | [Component syntax](fruitfly_agent/runtime_spec/COMPONENTS.md) · [Inspect and export](fruitfly_agent/run/configuration/README.md#inspect-and-export-a-system) |
| Register a component or authorize edits | [Catalog](fruitfly_agent/lab/catalog/CONFIGURATION.md) · [Experiment fields](fruitfly_agent/experiments/CONFIGURATION.md) |
| Prepare a study | [Research controls](#edit-improvement-research-controls) · [Examples](examples/experiments/README.md) |

## Files and precedence

| Daily path | Purpose |
|---|---|
| `~/.fruitfly/config.yaml` | Selected profile, model roles and component references |
| `~/.fruitfly/models.yaml` | Named models, endpoints, declared capabilities including [Chat audio and video input](fruitfly_agent/providers/PROVIDER_GUIDE.md#send-audio-from-file-reads) and credential variable names |
| `~/.fruitfly/secrets.env` | Secret values for models, SSH and tools |
| `~/.fruitfly/default-config.yaml` | Source for **Restore default configuration** |
| `~/.fruitfly/projects/<project-id>/` | Project-specific sessions, artifacts and runtime state |

1. `--cwd` chooses the working directory for tools and project instructions.
   Local and SSH projects have separate identities.
2. Daily `--config` selects an existing file inside `~/.fruitfly/`.
   `--profile` selects a profile. Frozen execution uses `--system-bundle`.
3. Relative catalog and component references resolve from the file declaring
   them. Credentials come from `secrets.env` beside the selected config.
   Process variables win, including explicitly empty values.
4. The project root's `.env` and `models.yaml` are outside automatic discovery.
   See [project instruction limits and launch options](fruitfly_agent/run/README.md#use-local-project-instructions)
   to change the 32 KiB prompt budget or require complete guidance.

## Configure a model

Choose **Model → Add model… → API**. Pick the service and protocol, enter the
model ID and its limits, confirm capabilities and supply the key through hidden
input. Review the draft before saving. Validation checks the format locally.
An inference request contacts the service and may incur charges.

The catalog label and service model ID can differ. Assign the label to
`models.roles.executor`. Supported auxiliary roles can use `{inherit: executor}`.
Use separate labels to give one model different parameters for different roles.
Changes affect future loads. Active runtimes and frozen trials retain their
loaded values.

See [wizard and YAML fields](fruitfly_agent/run/configuration/MODELS.md),
[protocol parameters](fruitfly_agent/providers/PROVIDER_GUIDE.md) and
[template installation](examples/configuration/README.md).

## Connect a subscription plan

Use `/config` → Model → Add model → Subscription, then choose OpenCode Go or ChatGPT.
Connect an account, search its cached directory, select a model and save/apply.
The wizard saves API and subscription models to the catalog referenced by
top-level `models.file`. Profiles assign its aliases through `models.roles`.
The account manager stores credentials
independently of model drafts. Startup uses saved model definitions. The picker
reads its local cache and refreshes stale directories in the background.
See [Connections](fruitfly_agent/providers/connections/README.md) for the current
`connections` grammar, explicit credential backend, output budgets and limits.
Account tokens never enter project
YAML, Session manifests, frozen exports or task-container preparation.

For an OpenCode Go subscription, a connection may reference a key variable in
`~/.fruitfly/secrets.env` through `credential.env`. See the [Go connection
guide](fruitfly_agent/providers/connections/methods/opencode_go/README.md#use-a-workspace-secret-variable)
for the configuration example.

For a server without a browser, use the explicit
[headless account commands](fruitfly_agent/providers/auth/README.md#authorize-a-headless-host).
The same guide describes deploying one selected registration through SSH without
copying host identity or unrelated accounts.


Harbor subscription execution uses temporary host-issued access grants rather
than copying account credentials. Machine-local transport settings belong to
[Harbor configuration](fruitfly_eval/harbor/README.md#connect-subscription-models).
Temporary descriptors are not model configuration and must not be saved or exported.

## Route model requests

Managed HTTP clients default to direct connections, ignoring terminal proxy
variables. Open **Configure → Network and proxy** or **/config → Network and proxy**
to list all network services on one page. Set Proxy address once, then use Space
or Enter to switch each service between Direct and Proxy. API key services and
subscriptions appear separately. Direct explicitly ignores terminal proxy variables. Use **model → Group API models…**
to stage an explicit grouping of existing inline API models. Reference a network policy with `network: {file: network.yaml}` at
the root of the selected system configuration. Named catalog connections share
one route across their models. See the [network guide](fruitfly_agent/network/README.md)
and [example policy](examples/configuration/network.example.yaml).

## Environment variables

| Variable | Purpose |
|---|---|
| `FRUITFLY_MODEL_PROFILE` | Initial model choice when no harness configuration has been saved; unset, empty, or whitespace-only means unselected |
| `FRUITFLY_EVENT_STREAM_PATH` | Optional JSONL event output in one-shot mode |
| `FRUITFLY_MODEL_USAGE_PATH` | Optional atomic request receipts with status and reported usage |
| `NO_COLOR` | Disable terminal colors |
| Model-specific `api_key_env` | Name of the variable containing that model's API key |
| `FRUITFLY_SSH_USERNAME` / `FRUITFLY_SSH_PASSWORD` | Secret SSH account/password; `remote-env.username_env` and `password_env` can select different variable names |
| `BRAVE_SEARCH_API_KEY` / `TAVILY_API_KEY` | Secret used by the selected web search backend; optional `web-search-tool.api_key_env` overrides the variable name |
| `DEEPSEEK_API_KEY` | Model credential used by the DeepSeek model examples |
| `DEEPSEEK_SEARCH_API_KEY` / `DEEPSEEK_FETCH_API_KEY` | Separate default secrets for DeepSeek search and fetch. Each tool's `api_key_env` can select another variable, including the model key when explicit reuse is wanted. |

[Secret template](examples/configuration/.env.example) contains public placeholders. Internal IPython subprocess variables are managed by the runtime and are not user settings.

With no initial choice, a sole catalog entry is selected automatically. With multiple entries, the startup panel directs interactive users to Configure; one-shot startup requires an explicit choice. Unknown nonblank names are rejected with available choices. Saved harness selections take precedence over `FRUITFLY_MODEL_PROFILE`. Optional Eval installation material is configured separately in [Eval](fruitfly_eval/README.md).

## Apply settings to the current conversation

While idle, choose `/config` and edit the draft.

| Choice | Effect |
|---|---|
| Save and apply to this conversation | Start the replacement, commit the files and continue with the current history. |
| Continue configuring | Return to the editor. |
| Discard changes | Restore saved choices and keep the running configuration. |
| Return with draft | Keep edits for later review. |

Preparation validates history and required artifacts before replacement. A
failed start or commit keeps the current runtime and draft. File rollback
cannot reverse external service effects or guarantee recovery from a crash.
No earlier model or tool work is replayed. See [Run configuration](fruitfly_agent/run/configuration/README.md#files-and-ownership).

## Restore default configuration

Choose **Restore default configuration** near the end of the editor. The daily
CLI reloads `~/.fruitfly/default-config.yaml` and stages its prompt, components,
limits and bindings in the selected profile. Your model selection, catalog,
credentials and other profiles remain unchanged. A missing or invalid source
leaves the draft untouched. Review and apply or discard the changes.

Use the [daily templates](examples/configuration/README.md) to initialize
missing files. Selecting `~/.fruitfly/default-config.yaml` directly opens a
read-only controller. The separate `fruitfly-agent-lab init` command creates
workspace files for experiments. See [experiment setup](examples/experiments/README.md).

## Select a prompt or mechanism

A profile groups behavior and instructions under **H**, retained state under
**S**, and improvement policies under **I**. Daily profiles, experiment
baselines and candidates use one [component grammar](fruitfly_agent/runtime_spec/COMPONENTS.md).
Unknown fields and configuration version markers are rejected.

| Task | Guide |
|---|---|
| Choose a base prompt | [Base prompt](fruitfly_agent/lab/base_prompt/README.md) |
| Control capacity, reduction and memory | [Context manager](fruitfly_agent/lab/context_manager/README.md) · [File memory](fruitfly_agent/lab/context_manager/augmentation/memory/methods/file_memory/README.md) |
| Select local or remote tools | [Environment](fruitfly_agent/lab/environment/README.md) · [SSH](fruitfly_agent/lab/environment/methods/remote/README.md) |
| Configure web access and resource acquisition | [Web tools](fruitfly_agent/lab/tools/web/README.md) · [Example](examples/configuration/web-media.example.yaml) |
| Configure Agent workflow | [Task management, verification, work products and delegation](fruitfly_agent/lab/agents/README.md#configure-agent-workflow) |
| Verify work and opt into text review | [Task verification](fruitfly_agent/lab/agents/verification/README.md) |
| Delegate work and inspect child limits | [Subagents](fruitfly_agent/lab/agents/subagent/README.md) |
| Set per-turn limits | [Execution policy](fruitfly_agent/runtime_spec/README.md#record-host-execution-conditions) |

Use `{default: true}` to follow a registered owner default. An explicit document
keeps its source even if its values match a default. Ordinary saves preserve
references. Candidate materialization and export freeze effective values and
declared resources. Reload if a source changes while a draft is open.

## Connect MCP tools

Install the optional `fruitfly-agent[mcp]` extra and install each server separately.
Copy [mcp.example.yaml](examples/configuration/mcp.example.yaml) to
`.fruitfly/mcp.yaml` **inside the local workspace** only when absent, then replace its placeholders. Enable
`mcp-tools` under Tools; its `config` parameter defaults to that workspace-local
file. Saving alone starts nothing. Start or apply the profile to review and
authorize each local stdio process before its catalog is frozen.

Keep credentials in the secret environment. `secret_env` maps child variable names
to host variable names; `env` contains non-secret values recorded in identity.
The CLI denies process startup without an interactive TTY; embedders must supply
an explicit startup approval callback. Tool calls then use separate per-tool
approvals. Local execution grants do not authorize MCP calls.

Stdio runs on the local Agent host even when the file/Bash execution environment
is remote. `/status` shows both independently. Catalog changes and disconnected or
uncertain calls require explicit configuration application; there is no automatic
restart or replay. See [the client guide](fruitfly_agent/lab/mcp/README.md) for
limits, supported schemas, artifacts and recovery, or the independent
[REA example](examples/mcp/rea/README.md). HTTP/OAuth and an outbound FruitFlyAgent
MCP server are not implemented.

## Host execution policies

The standard interactive host uses its built-in guarded strategy: ordinary
workspace files are accessible, credential paths are protected, and external
file access or code execution requests confirmation. There is no permission
configuration file or menu. Embedded hosts can inject `PermissionPolicy` through
`RunApplicationFactory(permission_policy=...)` or `build_runtime(permission_policy=...)`.
Model/harness YAML cannot select or expand host permissions.

| Launch | Tool execution |
|---|---|
| Normal interactive/headless | Guarded; unavailable confirmation means deny |
| Fresh headless `--approve-tools` | Approve ordinary confirmation requests once; protected checks remain |
| Fresh headless `--unrestricted` | Skip application permission checks, preserve the backend and its task environment |

`--unrestricted` requires a new non-interactive task, rejects resume and conflicts
with `--approve-tools`. It does not detect Docker or create isolation. Eval passes
it explicitly inside Harbor task containers; Harbor/Docker bound filesystem,
process and network access. Timeout, cancellation, cleanup and logging still run.
The unrestricted strategy permits access to files normally protected by the
application, including credential and Session paths. Reports identify this mode.

Host code can construct the same strategy with `PermissionPolicy.unrestricted(workspace)`.
Assembly calls `prepare_environment` and `bind` on the chosen strategy; tools and
Agent algorithms share the same execution path. No benchmark conditions enter
Core. See [Run](fruitfly_agent/run/README.md#bind-host-permission-policy) and
[Environment](fruitfly_agent/lab/environment/README.md#select-an-execution-strategy).

Configuration forms share a credential draft saved alongside harness/model changes.
SSH account/password input uses the same hidden-input and ignored secret-file
storage as API keys. Only variable names enter mechanism parameters. Cancel and
discard do not persist new credentials; ordinary save failures roll back written
files. Restricting model file tools does not disable configuration forms.
Runtime approval is temporary and never saved as a permanent grant. Approved
local code still has current-user permissions; isolation is not implemented.

Host-owned `PermissionPolicy.allow_network=True` allows declared network-read tools; false denies them before execution. This does not restrict Providers, live context or approved shell code. Search/fetch credentials use the same process-over-secret-file precedence as model credentials. Their **Set up…** forms accept hidden keys and share the model credential draft and save transaction. Keys are written only when configuration is saved; manual secret-file/environment setup remains supported. Never put key values in mechanism parameters.

## Name and select projects

The startup Projects menu lists recorded execution workspaces and accepts a new
working directory. Project names can be edited and reset. Display names are stored
in `~/.fruitfly/projects/<project-id>/display.json`. Execution identity determines session and
artifact locations. SSH projects are verified against the connected workspace
when startup connects; `--configure` keeps project selection available before connecting.

## Use model and session shortcuts

`/model [ALIAS]` saves and applies a configured executor choice while retaining the
conversation. `/new` opens a fresh Session using saved configuration. Both require
idle work and no unsaved configuration draft. Use `/config` to apply or discard
existing edits first. The editor labels draft values separately from active status.
See [terminal shortcut semantics](fruitfly_agent/interactive/terminal/README.md#switch-models-and-start-fresh)
for failure handling and runtime-state replacement.

## Edit Improvement research controls

Improvement commands default to `.fruitfly/improvement.yaml`; an explicit `--config`
selects another document. Eval retains its independent experiment entry. The
[research configuration guide](fruitfly_agent/experiments/CONFIGURATION.md) owns stage
inputs, directions, allowances and field grants. Algorithm defaults stay in their
registered owner resources; daily customizations use referenced component files.
Import source and task paths must exist before the corresponding stage executes.
Reading/showing configuration performs no model work; explicitly running model or
execution stages can incur charges.

The [work-products component](fruitfly_agent/lab/agents/work_products/README.md)
uses the same H document syntax for daily and restricted Agent roles. Existing
explicit profiles opt in with `H.work-products: {default: true}`; installed
workspace templates enable it. Saving configuration does not rewrite existing
workspace profiles or publish working files as retained S content.

| Workspace file | Purpose |
|---|---|
| `.fruitfly/default-config.yaml` | Baseline system profile for experiments |
| `.fruitfly/models.yaml` | Model catalog referenced by the generated workspace baseline |
| `.fruitfly/secrets.env` | Workspace credentials for experiments, separate from daily setup |
| `.fruitfly/experiment.yaml` | Default Eval entry and generated task-set study. Pass it explicitly to Improvement when using that study. |
| `.fruitfly/improvement.yaml` | Independent stage selection, inputs, limits and field grants |
| `.fruitfly/eval-host.yaml` | Optional host settings for benchmark preparation |
| `.fruitfly/tasks/` | Explicit task materials |

For a controlled comparison, start with the [grouping example](examples/experiments/grouping/README.md).
Read [stage contracts](fruitfly_agent/lab/improvement/DEVELOPER_GUIDE.md)
for authorization, retained evidence and the limits of a proposal. Execution
requires an explicitly registered backend. Model and task stages can incur costs.

Independent research `compare` defaults to deterministic measured reporting. The
comparison I component owns method selection and frozen bootstrap defaults;
`settings.method: model` explicitly selects the model evaluator. Native execute
measurements flow directly into comparison. See [comparison configuration](fruitfly_agent/experiments/CONFIGURATION.md)
and [selected-task validation](examples/experiments/small-batch/README.md).

Eval machine configuration can reference an owner-specific backend document with
`backend.file`. Backend settings stay outside model catalogs and research stage
parameters. See [backend ownership](fruitfly_eval/backends/README.md) and
[host settings](fruitfly_eval/harbor/README.md).

See [optional progress capabilities](fruitfly_agent/lab/catalog/CONFIGURATION.md#configure-optional-progress-capabilities) to enable tracked objectives, checks and bounded context.
