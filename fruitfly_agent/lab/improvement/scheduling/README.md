# Schedule Multi-Group Optimization

[Up: Improvement](../README.md)

The `improvement-scheduling` I component selects which contrastive groups from
`group-plan.json` drive each RSI generation and reconciles candidate outcomes
without cross-patch merge conflicts.

Select one mutually exclusive method under `parameters.settings.method`:

| Method | Strategy | Selections / Gen | Reconciliation |
|---|---|---|---|
| [sequential_stratum](methods/sequential_stratum/README.md) | Strategy A: BCD + Bandit/UCB stratum rotation | 1 group | Commit 1 validated patch, update stage cooldown |
| [parallel_tournament](methods/parallel_tournament/README.md) | Strategy B: Cross-stage parallel tournament | 2–4 distinct stages | Commit at most 1 highest-gain winner |

Offline checks: `tests.lab.test_group_scheduling`.
