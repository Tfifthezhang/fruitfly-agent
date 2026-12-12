"""Validate classifications against immutable execution facts before selection."""
from fruitfly_agent.improvement.contracts.versions import canonical_json

LABELS = {'primary_stage', 'sub_mechanism', 'role_summary', 'confidence', 'stage_triggers'}


def validate_labels(row, stages=None):
    if not isinstance(row, dict) or set(row) != LABELS:
        raise ValueError('classification requires exactly the five profile labels')
    for key in LABELS - {'stage_triggers'}:
        if not isinstance(row[key], str) or not row[key].strip():
            raise ValueError('invalid profile field ' + key)
    if row['confidence'] not in ('high', 'medium', 'low'):
        raise ValueError('invalid profile confidence')
    triggers = row['stage_triggers']
    if not isinstance(triggers, list) or any(not isinstance(t, str) or not t.strip() for t in triggers):
        raise ValueError('invalid profile stage_triggers')
    if stages and not {row['primary_stage'], *triggers} <= stages:
        raise ValueError('unknown profile stage')


def validate_profiles(document, expected, *, stages=None):
    """Accept classifications only when their source facts match the frozen pool."""
    if not isinstance(document, dict) or any(
            document.get(k) != expected[k] for k in ('kind', 'protocol', 'scope_id')):
        raise ValueError('profile protocol or scope differs from the frozen pool')
    entries = document.get('entries')
    if not isinstance(entries, list) or not isinstance(document.get('producer'), dict):
        raise ValueError('profiles require entries and producer')
    remaining = {r['run_id']: r for r in expected['entries']}
    for row in entries:
        rid = row.get('run_id') if isinstance(row, dict) else None
        if not isinstance(rid, str) or rid not in remaining:
            raise ValueError('unknown or duplicate profile run_id')
        original = remaining.pop(rid)
        validate_labels({k: row.get(k) for k in LABELS}, stages)
        # JSON distinguishes booleans from integers and missing fields from null.
        facts = original.keys() - LABELS - {'source'}
        if not facts <= row.keys() or canonical_json({k: row[k] for k in facts}) != canonical_json(
                {k: original[k] for k in facts}):
            raise ValueError(f'{rid}: profile facts differ from execution')
    if remaining:
        raise ValueError('profiles do not cover the exact pool')
    return document
