"""Corrective feedback for failed writes."""
from .transitions import MOVES, TaskValidationError


def diagnosis(error, view, args):
    text = str(error)
    code = 'invalid_task_operation'
    for fragment, value in (
        ('revision conflict', 'revision_conflict'),
        ('successful Session', 'invalid_evidence_reference'), ('successful evidence', 'missing_evidence'),
        ('transition', 'invalid_transition'), ('dependency', 'unmet_dependency'),
        ('unknown correction', 'unknown_user_source'), ('verification', 'verification_required')):
        if fragment in text:
            code = value
            break
    result = dict(code=code, error=text)
    if isinstance(error, TaskValidationError):
        result.update(error.detail, plan_exists=bool(view['revision']))
    for item in view.get('items', []):
        if item['id'] == args.get('item_id'):
            result.update(status=item['status'], transitions=sorted(MOVES.get(item['status'], ())),
                          dependencies=item['dependencies'])
    return result
