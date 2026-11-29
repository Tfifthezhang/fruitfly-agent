# Parallel Tournament Scheduler

[Up: Scheduling](../../README.md)

Select `method: parallel_tournament` to run Strategy B: up to
`max_parallel_groups` (2 to 4) contrastive groups from **distinct** mechanism
stages compete in parallel on the shared parent `H_t`.

Reconciliation selects **at most one winner** (highest admissible net gain
above `min_net_gain`) to enter `H_{t+1}`, eliminating multi-patch merge
conflicts and policy interference.

Offline checks: `tests.lab.test_group_scheduling`.
