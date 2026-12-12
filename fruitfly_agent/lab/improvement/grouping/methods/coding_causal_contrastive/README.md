# Group coding failures by stage

[Up: Grouping](../../README.md) · [Offline example](../../../../../../examples/experiments/grouping/coding-contrastive.example.yaml)

Choose `method: coding_causal_contrastive`. The [installed defaults](defaults.yaml)
use model profiling, which can incur charges. Set `profile_mode: offline` to
classify locally. The [profiler](profiler.py) accepts the following stages and
retains `other` for weak signals.

| Stage | Examples of evidence |
|---|---|
| `env_prerequisite` | Setup, dependency or build loops |
| `mod_verification` | Edits with missing or stale checks |
| `delivery_isolation` | Temporary tests affecting final deliverables |
| `termination_budget` | Repeated attempts or time limits |

## Design

[Digest extraction](digest.py) reads trajectory events and shared execution
features. [Selection](algorithm.py) compares failures, timeouts and errors within
one execution identity. It separates zero-write and post-write termination
patterns. Unmatched failures appear in `residual_run_ids`.

Model profiling uses at most four workers and two attempts per record within
the shared request allowance. The [profile contract](../../README.md#stage-execution-and-context-handoff)
describes replay, recovery and anchor controls.

## Improvement surface

Grant `parameters.settings.similarity_weight` to vary the task similarity
penalty. Keep the pool and profile table fixed when comparing weights.
Run `tests.lab.test_stage_contrastive_grouping` offline.
