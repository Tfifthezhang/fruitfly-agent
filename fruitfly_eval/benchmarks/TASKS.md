# Select Benchmark Tasks

[Up: Benchmark Adapters](README.md)

Harbor tasks contain `instruction.md`, `task.toml` and an `environment/` definition.
Shared verifiers use `tests/test.sh`; independent verifiers own their test environment.
Multi-step tasks can override verifier settings and build contexts. Optional
`solution/` material is for task validation, not Agent input. Official verifiers
check resulting state and write rewards.

## Choose a registered dataset

These are declarations only. Standard Harbor entries use the [server guide](../SERVER_GUIDE.md).
WorkBuddy retains its [dataset owner and controller policy](../workbuddy/README.md), complete
dataset layout and native bridge through the same preparation/execution ports.

| ID | Dataset | Exact smoke task |
|---|---|---|
| `terminal-bench` | `terminal-bench/terminal-bench-2-1` | `terminal-bench/fix-git` |
| `terminal-bench-4` | `terminal-bench/terminal-bench@4.0.0` | `terminal-bench/interleaved-vigenere` |
| `swe-bench` | `swe-bench/swe-bench-verified` | `swe-bench/psf__requests-1142` |
| `workbuddy-code` | `wb-bench-code-v1.0` | `api_contract-hard-openapi_params` |

For [τ²-bench](../tau2/README.md) and [AppWorld](../appworld/README.md)
set an exact string ID in the owner file's `smoke_task`. The selection is
checked against the SDK inventory and enters preparation identity.
Use a full tasks-only preparation to inspect IDs. For these CPU worlds,
`no_gpu` and `full` cover the selected domain or split.

## Choose one of three selections

| Variant | Meaning |
|---|---|
| `smoke` | One exact declared task, preserving its original resources |
| `no_gpu` | Exclude GPU requirements in effective Agent, Verifier, step and Compose-service definitions |
| `full` | Every resolved task with its declared resources |

Use `prepare --tasks-only` before image downloads/builds to inspect selected and
excluded tasks, role/step requirements, exact local image references and build
contexts. Absence of a GPU requirement cannot be established for external Compose
includes or service inheritance; `no_gpu` excludes these conservatively and records
why. Undeclared resource needs in scripts or external services remain unverified.
No fixed task counts or benchmark-specific CPU lists drive this filtering.

Selection records identify registry versus local scope. A local directory does
not prove official dataset coverage. Only the frozen selected task set determines
required result coverage: every selected task must appear exactly once per attempt.
Missing, unexpected or duplicate attempts fail the report and suppress aggregates.
A single smoke validates its execution path, not a representative dataset score.

## Preserve task and image identity

Task images do not replace host-side instructions, configuration and verifier
material. Resolve tasks through Harbor's public dataset API or export a flat local
collection. `task_directory` accepts one task or immediate `<task>/task.toml` children.
WorkBuddy instead requires the complete dataset root with `dataset.toml`, `tasks/`
and shared verifier resources. It snapshots these together before selecting exact
task names.
Nested downloaded revision caches for standard Harbor datasets must be exported first. `@version` pins a dataset
revision; unversioned declarations resolve during preparation.

Preparation preserves content hashes, explicit setup diffs and actual image
identities. Full repository references, including digests, must resolve locally;
a short tag or matching image ID alone is insufficient. Keep instructions, scoring,
resource declarations and digests unchanged. Shared dependency setup and exact
`tests/` patches belong to the machine contract, not benchmark-specific code.

Keep preparation and job artifacts for comparisons. See
[Harbor preparation](../harbor/README.md) and [Eval results](../README.md#inspect-results).
