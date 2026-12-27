"""Reliability over complete independent task attempts (τ²-bench pass^k)."""
from collections import defaultdict
from math import comb
from statistics import mean
from fruitfly_eval.backends.metrics import metric

COUNTERS = ('agent_turns', 'user_turns', 'tool_calls', 'user_tool_calls',
            'simulator_input_tokens', 'simulator_output_tokens', 'simulator_cost_usd')
NAMES = ('pass_hat_1', 'pass_hat_2', 'pass_hat_4', *COUNTERS)


def aggregate(valid, attempts, inventory):
    groups = defaultdict(list)
    for row in valid:
        groups[row['task_id']].append(row['status'] == 'passed')
    for k in sorted({1, 2, 4, *range(1, attempts + 1)}):
        values = [comb(sum(rows), k) / comb(attempts, k) for rows in groups.values()
                  if len(rows) == attempts and k <= attempts]
        complete = len(values) == len(inventory) and bool(values)
        yield metric(f'pass_hat_{k}', mean(values) if complete else None, len(values))
