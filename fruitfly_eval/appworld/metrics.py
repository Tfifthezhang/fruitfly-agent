"""Per-attempt goal completion. A partial scenario cannot establish SGC."""
from collections import defaultdict
from statistics import mean
from fruitfly_eval.backends.metrics import metric

COUNTERS = ('execution_count', 'api_call_count', 'execution_error_count')
NAMES = ('tgc', 'sgc', *COUNTERS)


def aggregate(valid, attempts, inventory):
    scenarios = {row['id']: row['scenario'] for row in inventory}
    groups = defaultdict(list)
    goals = []
    for row in valid:
        passed = row['status'] == 'passed'
        goals.append(passed)
        groups[(scenarios[row['task_id']], row['execution']['attempt'])].append(passed)
    completed = [all(outcomes) for outcomes in groups.values() if len(outcomes) == 3]
    yield metric('tgc', mean(goals) if goals else None, len(goals))
    yield metric('sgc', mean(completed) if completed else None, len(completed))
