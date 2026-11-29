"""Rank group neighbors by task-description term Jaccard overlap."""
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash


def select(tasks, features, *, method='text', position=0, size=3, seed=0):
    ordered = sorted(tasks, key=lambda task: (content_hash(canonical_json([seed, task])), task))
    if position >= len(ordered):
        raise ValueError('group position outside source pool')
    anchor = ordered[position]
    if size == 1:
        return [anchor]
    neighbors = [task for task in ordered if task != anchor]

    def similarity(left, right):
        lhs, rhs = set(features[left]['terms']), set(features[right]['terms'])
        return len(lhs & rhs) / len(lhs | rhs) if lhs or rhs else 0

    neighbors.sort(key=lambda task: -similarity(anchor, task))
    return [anchor, *neighbors[:size - 1]]
