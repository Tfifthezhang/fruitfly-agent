"""Finite measurements only. Unknown observations retain zero samples."""
from statistics import mean


def metric(name, value, n, unit='ratio', aggregation='mean'):
    return {'name': name, 'value': value, 'sample_count': n if value is not None else 0,
            'unit': unit, 'aggregation': aggregation}


def report(trials, owner, attempts, inventory):
    valid = [t for t in trials if t['status'] != 'error']
    total = len(trials)
    rows = [metric('error_rate', (total - len(valid)) / total if total else None, total),
            metric('timeout_rate', sum(t.get('error', {}).get('type') == 'TimeoutError'
                                      for t in trials) / total if total else None, total),
            metric('success_rate', mean(t['status'] == 'passed' for t in valid) if valid else None, len(valid))]
    for name in ('official_reward', 'latency_ms', 'input_tokens', 'output_tokens', 'cost_usd', *owner.COUNTERS):
        values = [row['value'] for t in trials for row in t['metrics']
                  if row['name'] == name and row['value'] is not None]
        rows.append(metric(name, mean(values) if values else None, len(values), unit(name)))
    rows.extend(owner.aggregate(valid, attempts, inventory))
    return rows


def unit(name):
    if name.endswith('_usd'):
        return 'USD'
    if name.endswith('_tokens'):
        return 'tokens'
    if name.endswith('_ms'):
        return 'ms'
    return 'ratio' if name == 'official_reward' else 'count'
