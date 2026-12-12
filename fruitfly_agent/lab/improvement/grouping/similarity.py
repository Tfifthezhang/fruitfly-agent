"""Per-plan weighted Jaccard similarity with exact arithmetic."""
from collections import Counter
from fractions import Fraction
from functools import lru_cache
import re


def task_similarity(pool, pattern):
    terms = {task.task_id: set(re.findall(pattern, (task.instruction or '').casefold()))
             for task in pool.tasks}
    frequency = Counter(word for words in terms.values() for word in words)
    weights = {word: len(pool.tasks) + 1 - count for word, count in frequency.items()}
    totals = {task: sum(weights[w] for w in words) for task, words in terms.items()}

    @lru_cache(maxsize=4096)
    def score(left, right):
        if left == right or not terms[left] or not terms[right]:
            return Fraction(1)
        intersection = sum(weights[w] for w in terms[left] & terms[right])
        return Fraction(intersection, totals[left] + totals[right] - intersection)

    def similarity(left, right):
        return score(left, right) if left <= right else score(right, left)

    return similarity
