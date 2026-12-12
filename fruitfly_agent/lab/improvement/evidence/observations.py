"""A batch-local index. Preserve observation order and all conflicting outcomes."""


class ObservationIndex:
    def __init__(self, observations):
        # Keep singleton rows directly. Only duplicate run IDs need a collection.
        self._rows: dict[str, dict | list[dict]] = {}
        for item in observations:
            if not isinstance(item, dict) or not isinstance(rid := item.get('run_id'), str):
                continue
            prior = self._rows.get(rid)
            if prior is None:
                self._rows[rid] = item
            elif isinstance(prior, list):
                prior.append(item)
            else:
                self._rows[rid] = [prior, item]

    def for_run(self, run_id):
        row = self._rows.get(run_id)
        if row is None:
            return ()
        return tuple(row) if isinstance(row, list) else (row,)


def execution_rows(pool, record):
    if isinstance(pool, ObservationIndex):
        return pool.for_run(record.run_id)
    return (item for item in pool.observations
            if isinstance(item, dict) and item.get('run_id') == record.run_id)


def official_outcome(pool, record):
    known = {row['semantics']['outcome'] for row in execution_rows(pool, record)
             if row.get('eligible', True) is True and isinstance(row.get('semantics'), dict)
             and row.get('semantics', {}).get('scope', 'execution') == 'execution'
             and row.get('semantics', {}).get('outcome') in ('met', 'unmet')}
    return next(iter(known)) if len(known) == 1 and record.status == 'completed' else 'unknown'
