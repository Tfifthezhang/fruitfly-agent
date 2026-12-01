# Causal Contrastive Grouping

[Up: Grouping](../../README.md)

`method: causal_contrastive` is the default domain-agnostic contrastive batching
algorithm. It stratifies executions across continuous and binary rewards,
clusters failures by Harness mechanism signals (without Coding-specific priors),
minimizes surface task similarity (`Sim_Z`), and pairs each cluster with a
passing or high-score Near-Miss anchor.

Offline checks: `tests.lab.test_causal_contrastive_grouping`.
