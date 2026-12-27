# Eval

[Up: FruitFlyAgent](../README.md)

Evaluate one native FruitFlyAgent configuration. Choose Harbor task containers,
[τ²-bench](tau2/README.md) text simulations or [AppWorld](appworld/README.md)
code tasks. Each backend owns environment preparation and official scoring.
The interaction engines use independently installed SDKs and private Agent
processes. The container instructions below apply to Harbor-backed datasets.
Interactive improvement remains independent of Eval.

The independent [experiment CLI](../fruitfly_agent/experiments/README.md) provides
`fruitfly-agent-lab eval` with file defaults, alongside separate Improvement and
RSI commands. Existing `fruitfly-agent-eval` and `python -m fruitfly_eval` invocations remain
supported. [api.py](api.py) exposes reusable operations; [service.py](service.py)
owns preparation/check/report/stop without argument parsing or runtime imports.

`prepare --tasks-only` resolves and freezes task definitions, reports exclusions,
build contexts and exact local image references, and starts no containers. Full
preparation records controller versions and declared dependency conflicts. Changed
controller packages invalidate readiness; reviewed metadata conflicts remain
explicitly unverified rather than being hidden by a successful smoke.

For ordered server setup, private-file transfer, YAML/JSON generation and the
smoke-to-full workflow, use the [Server Evaluation Guide](SERVER_GUIDE.md).

## Install and inspect

For Harbor use Python 3.12+, Docker Engine and Compose v2:

```bash
.venv/bin/python -m pip install -e '.[benchmarks]'
docker info
docker compose version
.venv/bin/python -m fruitfly_eval catalog --json
```

| Item | Support |
|---|---|
| Datasets | Terminal-Bench 2.1, Terminal-Bench 4.0.0, SWE-bench Verified, WorkBuddy Code v1.0; see [task selections](benchmarks/TASKS.md) |
| Backend | Harbor `0.23.0` for the four container datasets |
| Selection | `smoke`, tasks without GPU requirements (`no_gpu`), or all tasks (`full`) |
| Formats | Requests and host files have one format without version markers; results/reports and preparation receipts retain their record versions |
| Output | `.fruitfly/eval/<evaluation-id>/` |

Preflight checks Harbor/Docker availability and Engine/Compose access. It does
not prove dataset access, cached image tags, architecture compatibility, disk
space or model connectivity. All datasets share the same three selections.
`no_gpu` excludes declared GPU requirements across effective roles, steps and
Compose services before image preparation; `full` retains all resolved tasks.
Task resources remain official. Review exclusions and scope in the preparation receipt.

Shared and separate verifier environments use the same Harbor adapter. Independent
verifiers receive prepared dependency assets/caches, without Agent runtime mounts
or model credentials. Harbor owns artifact transfer and scoring.

## Run an evaluation


Unless `runtime.config_path` is supplied, Eval selects the workspace's
`.fruitfly/default-config.yaml` and its default profile. The runtime object and
profile may be omitted; `working_directory` defaults to the process workspace.
Relative configuration paths resolve from that workspace. Explicit configurations
remain supported. Missing/invalid defaults fail without daily fallback. Prepare
the independent [default files](../CONFIGURATION.md#restore-default-configuration)
before execution.

Create a request using the [evaluation guide](DEVELOPER_GUIDE.md), configure
the [machine runtime and dependencies](harbor/README.md), and, for subscription
models, complete [server authorization](SERVER_GUIDE.md#prepare-subscription-authorization-on-a-shared-server) and baseline catalog selection. Then run:

```bash
# Preparation can download/build/start containers; no model requests.
.venv/bin/python -m fruitfly_eval prepare --request .fruitfly/eval-request.json --tasks-only
.venv/bin/python -m fruitfly_eval prepare --request .fruitfly/eval-request.json
.venv/bin/python -m fruitfly_eval check --request .fruitfly/eval-request.json
# Agent/model requests and official verification; may incur charges.
.venv/bin/python -m fruitfly_eval run --request .fruitfly/eval-request.json --events jsonl
.venv/bin/python -m fruitfly_eval report '<EVALUATION_ID>' --json
```

Use `stop '<EVALUATION_ID>'` to request scoped shutdown and confirm cleanup.
Each attempt starts a separate native Agent session. `completed` means reports
were assembled; inspect trial failures and infrastructure errors. A smoke result
is not a representative full-dataset score. See [task selection](benchmarks/TASKS.md).

## Select installation material

A complete source checkout is discovered automatically. Set `FRUITFLY_EVAL_PACKAGE`
to an absolute source directory or built wheel to override it during `prepare`. Material must
identify `fruitfly-agent` version `0.1`. Source staging includes package Python, declared runtime resources, build inputs,
README and license notices. Wheel staging preserves the shipped package resources
and license notices. Both exclude local secrets and sessions. The shared inventory
owns validation, copying and content identity; see [material preparation](harbor/README.md#freeze-complete-installation-material).
Preparation freezes that source and an existing Linux runtime. Each trial records
SHA-256 source/wheel inputs in `agent/installation.json`. The trial installation
hook probes the mounted interpreter and stages configuration; it never installs
Python, creates a venv or runs pip. Task Python versions remain independent.

The selected profile uses the [shared runtime specification](../fruitfly_agent/runtime_spec/README.md).
Declared execution parameters are validated and preserved during staging.
Schema-2 staging preserves the full H/S/I documents and role bindings through the
shared loader. Referenced model definitions are staged before Harbor starts;
inactive roles retain catalog metadata without requiring unused credentials. Enabled mechanism dependencies are resolved through
Catalog without Provider construction. Missing required credentials and remote
execution environments are rejected before launching tasks. Unselected models
and unrelated credential variables are excluded. Explicit
content-addressed prompt and component bindings are hash-checked and copied into
each task's artifact store. Mutable host memory, Skill directories, arbitrary
workspace files and external services are not copied. Use inline initial text,
explicit immutable bindings or inputs already provided by the task. State created
inside an attempt is discarded with its environment; Eval does not carry learning
between tasks or optimize the Agent.

Secrets come from the workspace `.fruitfly/secrets.env`
and process environment; process values win. API model keys and enabled mechanisms' Catalog-declared credentials reach the
Agent through environment variables. Subscription credentials stay on the host;
task containers receive temporary model relay grants instead.
Values are absent from request JSON and runner arguments. See
[Configuration](../CONFIGURATION.md#files-and-precedence).

The container invokes the normal CLI with explicit `--unrestricted`. The chosen
host strategy leaves the task backend unwrapped, allows tools without approval
and preserves the task environment. Application directory, credential-file and
Session-file restrictions do not apply. Harbor/Docker supply isolation; timeout,
cancellation, cleanup and logging remain active. No permission settings file is
staged or loaded. Agent configuration contains no permission preference. Task
images can still need network access for task and verifier dependencies. Those
downloads use separately prepared assets/caches, without making the Agent runtime writable.

## Inspect results

| Artifact | Meaning |
|---|---|
| `report.json`, `report.md`, `trials/` | Official outcomes and available measurements |
| `artifacts/harbor/config.yaml`, `models.yaml` | Selected configuration |
| `artifacts/harbor/runtime.json` | Source selection, configuration/model hashes and unrestricted execution mode; no key values |
| `artifacts/harbor/preparation.json`, `readiness.json` | Controller package identity/conflicts, selected/excluded tasks, frozen runtime/images and checks; verifier/model execution can remain unverified |
| `artifacts/harbor/control.json`, `cleanup.json` | Tokenized process ownership and confirmed/unconfirmed cleanup |
| Harbor trial `agent/session.jsonl` | Authoritative canonical Session |
| Harbor trial `agent/trajectory.json` | ATIF-v1.7 projection with tools and observations |
| Harbor trial `agent/installation.json` | Exact source/wheel input hashes |
| Harbor trial `agent/runtime.json` | Shared frozen configuration/model/policy receipt |
| Harbor job/trial logs | Setup, Agent execution, verifier output and exceptions |
| Harbor trial `fruitfly-environments/` | Exact Agent and separate-verifier environment ownership for cleanup |

ATIF does not reconstruct request-specific context projections or auxiliary model
calls. Missing usage/cost remains unknown. The native Session retains original
records. Invalid conversion is reported in Agent metadata rather than fabricating
a complete trajectory.

Trial `execution` records and report `readiness` counts distinguish execution
errors from scored failures. Reward 0 can have a completed execution path.
Missing/ambiguous reward is an execution error. Original exceptions and rewards
remain available; qualified traceback summaries supplement the original logs.
End timestamps alone do not prove phase success. Existing metric rules continue
to exclude errored trials from the mean reward; raw rewards on errored trials
remain in execution evidence. No failures or zero rewards are automatically replayed.
Incomplete task/attempt coverage fails the report, retains available trial records
and omits aggregate benchmark metrics.

## Modules and offline checks

| Module | Responsibility |
|---|---|
| [Benchmarks](benchmarks/README.md) | Dataset declarations and shared Harbor adapter |
| [Backend capabilities](backends/README.md), [native bridges](bridges/README.md) | Independent preparation/control and complete native Agent launch |
| [WorkBuddy](workbuddy/README.md) | Official Code material, isolated controller and attributed outcomes |
| [Harbor preparation](harbor/README.md) | Machine paths, frozen tasks/runtime, verifier assets/caches and lifecycle |
| [catalog.py](catalog.py), [contracts.py](contracts.py) | Discovery and single-configuration requests |
| [execution.py](execution.py), [storage.py](storage.py), [report.py](report.py) | Evaluation lifecycle, artifacts and reports |
| [runtime.py](runtime.py) | Shared profile parsing, immutable artifacts and credential staging |
| [installation.py](installation.py), [harbor_agent.py](harbor_agent.py) | Validate material, check mounts and launch the native Agent |
| [runner.py](runner.py), [results.py](results.py) | Process/log handling and official result parsing |
| [trajectory.py](trajectory.py) | Canonical Session to ATIF projection |

```bash
.venv/bin/python -m unittest discover -s tests/eval -t . -v
```

Offline tests use fake Providers and local processes. Real container, registry and
model compatibility require a separately authorized smoke run.

## Register benchmark execution for Improvement

[The optional adapter](improvement/README.md) registers prepared task material,
a runner and official development measurements with the independent Improvement
framework. Improvement proposes and compares; RSI adopts and continues; Eval runs
one fixed configuration at a time. Daily/non-container tasks need neither Eval
nor Harbor. No implicit evolution or additional `eval improve` CLI is installed.

The Python package is `fruitfly_eval`; the CLI remains `fruitfly-agent-eval`.
Frozen launches use safe-path mode and verify both runtime package origins, so
task directories cannot shadow the installed Agent or Eval packages. Native
Session records retain structured Provider connection diagnostics. Launch and
cleanup exceptions preserve separate types and the original failure cause.

Harbor reports include [allowance capacity and incomplete coverage](harbor/README.md#inspect-allowances-and-incomplete-coverage).
Agent stage evidence uses the same Core Session codec as ordinary interaction;
Eval adds benchmark lifecycle facts without redefining Agent timing semantics.
Resume request drafts require explicit review and execution and do not alter the
original result or score denominator.

## Bind installed parameter resources

Preparation inventories declared package resources through the shared Runtime
specification service. Owner default YAML participates in validation, hashing and
copying for both source and wheel material. Improvement rejects prepared inputs
that differ from the current declared installation before task/model execution.
System staging freezes complete effective H/S/I parameters using the ordinary
Catalog path. Later owner-default changes do not alter an already staged config.

## Organize retained evidence

Ordinary `run` automatically organizes available evidence after execution retirement
and archival. It uses deterministic extraction and the shared Lab evidence indexer,
without the model Organizer role. Organization produces
no model requests, Docker jobs or new scores. Its status is reported separately
from official outcomes.

```bash
# Offline. Replace the placeholder with an existing evaluation directory.
.venv/bin/python -m fruitfly_eval organize --run /path/to/evaluation
# Copy registered compact materials into a relocatable evidence export.
.venv/bin/python -m fruitfly_eval organize --run /path/to/evaluation --output /path/to/export --portable
```

| Path | Contents |
|---|---|
| `evidence/manifest.json` | Observed trials, organization status and available expected-attempt coverage |
| `evidence/<trial>/overview.json` | Actual final/partial response, files, termination, usage and gaps |
| `evidence/<trial>/events.json` | Source ranges, request/tool relationships and native/derived event markers |
| `evidence/<trial>/coverage.json` | Separate collection, parsing, indexing, output, usage and identity states |
| `evidence/<trial>/sources.json` | Resource hashes and locations relative to the evidence directory |
| `evidence/material-inventory.json` | Availability of referenced external runtime/task material |

Normal output freezes compact reading materials and references available retained
diagnostics. `--portable` copies registered materials, including generated facts;
it does not copy all original trajectories or captured file bodies. External source
paths/hashes remain in `diagnostics/reading-scope.json`. Private
verifier inputs, external runtime/task snapshots and container image bytes are not
included. Original reports and scores remain unchanged when organizing history.
Organization cannot recover files that were never archived. An active or
unconfirmed-retirement record is rejected. Partial evidence is a successful
organization result with explicit gaps; per-trial organization errors return 1.
Captured files explicitly named in capture-policy `extra_paths` are retained as
material bytes during collection. Other captured files remain external unless
supplemented by exact identity. This supports task-specific evidence sets without
importing dependency trees. Retained native manifests, installation and host-runtime
receipts provide execution identity when they describe one normalized configuration.
Missing historical identity remains unknown; report labels cannot replace it.

[Capture settings and limits](harbor/README.md#capture-task-evidence) own remote
collection. [Improvement evidence](../fruitfly_agent/lab/improvement/evidence/README.md)
owns organization and paged reading. A standalone evidence directory is not an
automatic grant to an editor; the Improvement adapter registers permitted resources.

See [public execution accounting](improvement/README.md#read-public-execution-accounting) for native receipt adaptation,
reported subtotals and public Harbor termination evidence.


Subscription models use per-trial host relay grants. Account credentials and
refresh tokens stay on the host. See [subscription execution](harbor/README.md#connect-subscription-models).

[Backend capabilities](backends/README.md) separate preparation and explicit host
configuration from dataset declarations. Eval entry points consume those ports
without selecting a backend by concrete class or model identity.

The [WorkBuddy adapter](workbuddy/README.md) registers `workbuddy-code`, preserves
dataset-local resources and supports exact task selection and native Improvement
measurements. Its [controller recipe](../examples/experiments/workbuddy/README.md)
uses the unified 0.23.0 engine while retaining official dataset and verifier material.
Other WorkBuddy subsets and independent model judges are unsupported.

[Native host bridges](bridges/README.md) launch the complete frozen Agent
configuration through a shared CLI argument contract, retaining model connection
policy in Providers.
