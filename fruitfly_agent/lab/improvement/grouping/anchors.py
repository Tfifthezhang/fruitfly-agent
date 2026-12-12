"""Eligibility shared by primary and fallback anchor selection."""


def eligible_anchors(candidates, failures, usage, *, reuse, limit=None):
    excluded = {row['task_id'] for row in failures}
    for row in candidates:
        count = usage[row['run_id']]
        if row['task_id'] in excluded or (count and not reuse):
            continue
        if limit is None or count < limit:
            yield row
