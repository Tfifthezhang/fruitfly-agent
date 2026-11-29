# Sequential Stratum Scheduler

[Up: Scheduling](../../README.md)

Select `method: sequential_stratum` to run Strategy A: one contrastive group per
generation (`k_groups = 1`), advancing `H_t -> H_{t+1}` sequentially without
cross-patch merge conflicts.

Priority combines group quality `score`, exponential failure cooldown
(`cooldown_decay ** consecutive_failures`), and a UCB exploration bonus
(`exploration_bonus * sqrt(log(t + 2) / (1 + attempts))`) so rare stages are not
starved.

Offline checks: `tests.lab.test_group_scheduling`.
