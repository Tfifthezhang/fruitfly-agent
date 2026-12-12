# Compose one feedback group

[Up: Improvement](../README.md) · [Example study](../../../../examples/experiments/grouping/README.md) · [Stage inputs](../../../experiments/README.md#compose-one-feedback-batch)

The `group` stage takes one frozen pool. It publishes the selected executions
in `batch.json` and their membership, coverage and settings in `grouping.json`.
The selected group provides evidence for a hypothesis. A high grouping score
alone does not establish a causal effect.

## Supported methods

Set `id` and `implementation` to `improvement-grouping`, role `I`.
Choose one method in `parameters.settings.method`.

| Method | How it selects records | Editable field under `parameters.settings` |
|---|---|---|
| `fixed` | An authored group at `stages.group.position` with task IDs or explicit run grants | `batch_size` |
| `random` | Seeded partition of tasks with a possibly smaller final group | `batch_size` |
| `text` | Seeded task and neighbors ranked by Jaccard overlap of task terms | `batch_size` |
| [`causal_contrastive`](methods/causal_contrastive/README.md) | General mechanism signals and reward strata. Default method. | `similarity_weight` |
| [`coding_causal_contrastive`](methods/coding_causal_contrastive/README.md) | Four coding stages with passing references | `similarity_weight` |

[Registration](registration.py) rejects settings from another method.
Only the general contrastive method accepts `near_miss_threshold`.
The two contrastive methods use `failures_per_group` in place of `batch_size`.

## Stage execution and context handoff

[Factory](factory.py) selects the method. [Publication](publication.py) checks
the pool, requested position and selected identities. Contrastive methods
partition by execution identity. If no complete group is available, diagnostic
groups retain separate identities. Unknown provenance stays unknown.

An anchor is a reference execution from a different task. Fixed sizing selects
at most one anchor. Adaptive sizing permits up to `max_anchors`. Set the limit
to zero to compare failures alone. With `allow_anchor_reuse: false` an exhausted
reference remains unavailable even during fallback.

| Profile mode | Behavior |
|---|---|
| `offline` | Compute deterministic labels locally. |
| `supplied` | Provide one `stage-profiles.json` artifact through `stages.group.context`. Its protocol, pool, execution facts and method-specific reward data must match. |
| `model` | Use `models.roles.grouping`. Each attempted completion, including a retry, consumes request allowance. Network charges may apply. |

A supplied table bypasses model construction. The method rebuilds execution
facts from the frozen pool before ranking. A changed tool count, write count
or outcome invalidates the table. Classification labels may differ.

Contrastive output includes `group-plan.json` and `stage-profiles.json`.
The artifact writer attaches `grouping/context.json` to selected records for
[Evidence](../evidence/README.md), [Evidence selection](../evidence_selection/README.md)
and [Organizer](../organizer/README.md). Inspect `features.json` for task terms.

## Resume interrupted profiling

1. Look for `checkpoint` in the interrupted run's `report.json`. A completed
   model run publishes `checkpoint.json` among its outputs.
2. In the same artifact store, put the checkpoint hash in
   `stages.group.context` as the only input there. Keep `profile_mode: model`
   and the original pool, model, instructions and settings.
3. Select `group` again. The profiler checks each prompt hash and restores
   accepted labels. Unattempted records can use the new invocation allowance.
   Pending requests retain offline labels unless you explicitly set
   `stages.group.attempt: retry-unresolved`. Retrying may incur charges.

The profiler saves after its workers stop on completion, cancellation or an
exception. A forced process exit or failed storage write can leave no checkpoint.
A checkpoint records partial work. A supplied profile table is a complete input.
Do not pass both.

## Compare and optimize policies

An explicit grant admits one active field. The bounds are 1 through 100,000
for batch size and 0 through 16 for similarity weight. Seeds, profiling controls,
instructions and other policy fields stay protected. `candidate_group` compares
policies on a frozen pool without activating a version.

Run `tests.lab.test_grouping_integrity`, `tests.lab.test_research_grouping` and
`tests.experiments.test_stage_cli` offline.
