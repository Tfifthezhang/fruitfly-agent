"""Corrective feedback for failed writes."""
from .transitions import MOVES


def diagnosis(error, view, args):
    text = str(error)
    code = 'invalid_task_operation'
    for fragment, value in (
        ('revision conflict', 'revision_conflict'), ('duplicate item', 'duplicate_item'),
        ('successful Session', 'invalid_evidence_reference'), ('successful evidence', 'missing_evidence'),
        ('transition', 'invalid_transition'), ('dependency', 'unmet_dependency'),
        ('unknown correction', 'unknown_user_source'), ('verification', 'verification_required')):
        if fragment in text:
            code = value
            break
    result = dict(code=code, error=text)
    for item in view.get('items', []):
        if item['id'] == args.get('item_id'):
            result.update(status=item['status'], transitions=sorted(MOVES.get(item['status'], ())),
                          dependencies=item['dependencies'])
    return result
