# Compose one feedback group

[Up: Improvement](../README.md) · [Run an experiment](../../../experiments/README.md#compose-one-feedback-batch)

The independent `group` stage receives one frozen research pool. It publishes
a narrow `batch.json` and a separate research receipt, `grouping.json`. Bundle
consumers receive the narrow batch. The receipt records membership and the
composition settings.

Set the component ID and implementation to `improvement-grouping`, with role
`I`. Put component settings below `parameters.settings`.

## Supported methods

| Method | Selection behavior | Main parameters |
|---|---|---|
| `fixed` | Authored list at `stages.group.position` from `stages.group.members` (supports task IDs or `{task_id, run_ids}`). | `batch_size`, `seed` |
| `random` | Deterministic seeded partition of tasks in batches of `batch_size` (with smaller tail). | `batch_size`, `seed` |
| `text` | Task-description term Jaccard neighbors around a seeded anchor in `features.json`. | `batch_size`, `seed` |
| [`causal_contrastive`](methods/causal_contrastive/README.md) | Domain-agnostic contrastive trajectory batching with continuous-reward stratification and reusable anchors. | `sizing_mode`, `failures_per_group`, `max_failures`, `max_anchors`, `similarity_weight`, `near_miss_threshold`, `profile_mode` |
| [`coding_causal_contrastive`](methods/coding_causal_contrastive/README.md) | 4-stage Coding contrastive trajectory batching over `terminal_fail`, `timeout`, and `error` failures paired with reusable Near-Miss passing anchors. | `sizing_mode`, `failures_per_group`, `max_failures`, `max_anchors`, `similarity_weight`, `profile_mode` |

Cross-method settings (for example passing `batch_size` to `stage_contrastive`,
or profiling parameters to `fixed`/`random`/`text`) are rejected by `normalize`.

## Stage execution and context handoff

`factory.py` dispatches `execute_group_stage` and `create_profiler` for the
active `method` without method branches in hosts or workflow stages. When
`stage_contrastive` composes a batch:

- Failed outcomes (`terminal_fail`, `timeout`, `error`) are bucketed across the
  four Harness-controllable stages (`env_prerequisite`, `mod_verification`,
  `delivery_isolation`, `termination_budget`), with low-signal/unmatched records
  recorded in `residual_run_ids`.
- `eligibility.attach_group_context` attaches `grouping/context.json` (member
  roles, stage positioning, and uncertainty boundaries) to every record in the
  published batch.
- Downstream [Evidence](../evidence/README.md), [Evidence Selection](../evidence_selection/README.md),
  [Organizer](../organizer/README.md), and both Proposal backends (`workspace`
  and `gepa-reflection`) consume this shared context alongside `evidence/digest.json`.

See the [experiment recipe](../../../../examples/experiments/grouping/README.md).
Offline checks: `tests.lab.test_research_grouping`,
`tests.lab.test_stage_contrastive_grouping`, and `tests.experiments.test_stage_cli`.

## Compare and optimize policies

`GroupingTarget` exposes a dynamic Optimization surface matching the active method:

- `fixed` / `random` / `text`: `parameters.settings.batch_size` (`1..100000`)
- `stage_contrastive`: `parameters.settings.similarity_weight` (`0..16`, controls
  cross-domain surface-similarity penalty `lambda` when pairing same-stage failures)

All other settings, profiling controls, seeds, and instructions remain protected.
`candidate_group` runs isolated frozen-pool comparisons without activation.
