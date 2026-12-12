# Compare feedback composition

[Up: Experiments](../README.md) · [Grouping policies](../../../fruitfly_agent/lab/improvement/grouping/README.md)

## Inspect the study offline

```bash
.venv/bin/python -m fruitfly_agent.experiments improvement show --config examples/experiments/grouping/research.example.yaml
```

The example selects `import` and contains a placeholder archive path. For a real
study, copy [research.example.yaml](research.example.yaml), [runtime.example.yaml](runtime.example.yaml)
and [grouping.example.yaml](grouping.example.yaml) together. Update the archive
path, model catalog path and executor alias. Relative paths resolve from the
declaring file. Use the intended parent configuration as the baseline.

## Run one stage at a time

Set `next.stage` deliberately before each invocation. Run the command below
from the study directory with an installed CLI. Model and task stages can
contact external services and incur charges.

```bash
fruitfly-agent-lab improvement step --config research.example.yaml
```

| Stage | Action | Check |
|---|---|---|
| `import` | Read the completed archive offline. | Review `import_health` and per-run `evidence/digest.json`. |
| `group` | Choose the pool and group position. | Inspect `batch.json`, `grouping.json` and the contrastive plan. |
| `organize` | For contrastive analysis, reference [the organizer](organizer-contrastive.example.yaml) from the runtime profile. | Review citations, gaps and the reflection packet. |
| `propose` | Supply the selected group, organization output and explicit field grants. | Review the decision and proposed changes before separate verification. |

## Compare settings fairly

The default example uses `causal_contrastive`. For coding tasks, point
`I.improvement-grouping.file` at [coding-contrastive.example.yaml](coding-contrastive.example.yaml).
Both examples explicitly choose offline profiling.

Freeze `stage-profiles.json` for one method and pool. Reference its artifact
hash in `stages.group.context` and select `profile_mode: supplied`.
Change one control at a time. Use zero anchors to study failures alone, fixed
sizing for at most one reference, or adaptive sizing for multiple references.
Compare `similarity_weight` values with the same seed and profile table.

Where a host uses [Scheduling](../../../fruitfly_agent/lab/improvement/scheduling/README.md),
choose [sequential selection](scheduling-sequential.example.yaml) or
[a parallel tournament](scheduling-tournament.example.yaml). Selecting a policy
does not chain CLI stages.

Check the component files offline with `tests.architecture.test_example_configuration`.
