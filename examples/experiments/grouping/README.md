# Compare feedback composition

[Up: Experiments](../README.md)

Copy [runtime.example.yaml](runtime.example.yaml),
[grouping.example.yaml](grouping.example.yaml) and
[research.example.yaml](research.example.yaml) into your workspace. Replace the
model catalog, executor alias and completed-Eval path at their placeholders.
Keep the proposal baseline equal to the intended parent; historical evidence
does not reconstruct missing source or initial state.

## Run the progressive evidence funnel

1. Select `next.stage: import` and run `improvement step`. Import builds
   per-execution 5-dimension `evidence/digest.json` summaries and a pool-level
   `import_health` summary deterministically with zero model calls.
2. Select `next.stage: group`. The four supported grouping methods are:
   - `fixed`: single-trace or manually authored group baseline (`batch_size: 1`..N).
   - `random`: seeded random batching baseline (`batch_size`, `seed`).
   - `text`: task-description TF-IDF/Jaccard baseline (`batch_size`, `seed`).
   - `stage_contrastive`: 4-stage causal version-space contrastive batching
     (see [stage-contrastive.example.yaml](stage-contrastive.example.yaml)).
3. Select `next.stage: organize`. Use [organizer-contrastive.example.yaml](organizer-contrastive.example.yaml)
   for single-shot Contrastive Fork Card synthesis, producing unified
   `organization/reflection-packet.json` and `organization/contrastive-dossier.json`.
4. Select `next.stage: propose`. Both `workspace` (multi-component, tool-enabled)
   and `gepa-reflection` (single-shot reflection on `base_prompt.parameters.instructions.system`)
   consume the unified `reflection-packet.json` seamlessly.
5. For multi-generation closed-loop optimization across groups, configure
   `I.improvement-scheduling` with either
   [scheduling-sequential.example.yaml](scheduling-sequential.example.yaml)
   (Strategy A: UCB stratum rotation) or
   [scheduling-tournament.example.yaml](scheduling-tournament.example.yaml)
   (Strategy B: parallel tournament).

```bash
# Offline inspection; substitute your workspace copy of the research file.
.venv/bin/python -m fruitfly_agent.experiments improvement show --config examples/experiments/grouping/research.example.yaml
# Executes only next.stage; model/task stages may incur charges.
.venv/bin/python -m fruitfly_agent.experiments improvement step --config examples/experiments/grouping/research.example.yaml
```

For size-controlled ablations on `stage_contrastive`, freeze `stage-profiles.json`
once (`profile_mode: model`) and replay it (`profile_mode: supplied`) across:
- **Anchor-Contrastive (Full)**: `sizing_mode: fixed` (or `adaptive`) with `max_anchors: 1` or `2`
- **Failure-Only ablation**: `max_anchors: 0`
- **Cross-Domain ablation**: `similarity_weight: 0` vs `similarity_weight: 2..6`

See [Grouping](../../../fruitfly_agent/lab/improvement/grouping/README.md),
[Causal-Contrastive Grouping](../../../fruitfly_agent/lab/improvement/grouping/methods/causal_contrastive/README.md),
[Coding Causal-Contrastive Grouping](../../../fruitfly_agent/lab/improvement/grouping/methods/coding_causal_contrastive/README.md),
[Contrastive Organizer](../../../fruitfly_agent/lab/improvement/organizer/methods/contrastive/README.md)
and [Scheduling](../../../fruitfly_agent/lab/improvement/scheduling/README.md).
Offline checks: `tests.lab.test_research_grouping`,
`tests.lab.test_stage_contrastive_grouping`, `tests.lab.test_contrastive_organizer`,
`tests.lab.test_gepa_reflection`, and `tests.lab.test_group_scheduling`.
