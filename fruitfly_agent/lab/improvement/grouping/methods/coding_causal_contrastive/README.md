# Stage-Contrastive Trajectory Batching

[Up: Grouping](../../README.md)

Select `method: stage_contrastive` to compose minimal identifiable contrastive
batches across four Harness-controllable mechanism stages:

1. `env_prerequisite` — environment setup, dependencies, build/install loops
2. `mod_verification` — modification–verification coupling, missing/stale checks, edit-retry loops
3. `delivery_isolation` — separation between temporary/stress tests and final deliverables
4. `termination_budget` — long-horizon convergence and budget/time discipline

## Design

- **Non-binary failure retention**: `terminal_fail` (`completed` + official `unmet`),
  `timeout`, and `error` executions all remain eligible on the failure side.
- **Bounded 4-stage profiling**: `digest.py` reuses shared 5-dimension features
  from `evidence/digest.py` (`compute_trajectory_features` / `evidence/digest.json`)
  and builds a compact trajectory digest from `agent/0/reading-trajectory.jsonl`
  (or `evidence/events.json` fallback). `profiler.py` supports three modes:
  - `offline`: deterministic heuristic 4-stage classification (0 model calls).
  - `model`: 1 compact completion per execution via `models.roles.grouping`, with
    forgiving JSON extraction, checkpoint/resume, and explicit offline fallback on
    per-item errors.
  - `supplied`: replay a frozen `stage-profiles.json` artifact with 0 model calls.
- **Flexible minimal-core contrastive objective**: within each execution identity
  partition and stage bucket, start from a minimal identifiable core
  (`failures_per_group: 2`, `1` anchor) and maximize `Align_C - lambda * Sim_Z + gamma * NearMiss`.
  In `sizing_mode: adaptive`, expand up to `max_failures` and `max_anchors` only
  when marginal utility exceeds `min_marginal_gain`. Set `max_anchors: 0` to run
  the homogeneous failure-only ablation arm on the same profiles. Sub-mechanism
  regimes inside `termination_budget` (`zero_write` vs `post_write`) are explicitly
  separated.
- **Anchor reuse and residual isolation**: passing executions form a reference
  anchor pool (`allow_anchor_reuse: true` records reuse counts explicitly). Low-signal
  (`other`) or singleton leftover failures go to `residual_run_ids` instead of
  contaminating contrastive groups.

## Improvement Surface

The registered Improvement target exposes `parameters.settings.similarity_weight`
(integer `0..16`). All other settings and instructions remain protected.
`candidate_group` runs isolated frozen-pool comparisons without activation.

Offline checks: `tests.lab.test_stage_contrastive_grouping`.
