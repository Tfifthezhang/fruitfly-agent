"""Reconcile canonical messages without classifying natural language by keywords."""


def reconcile_inputs(state, original, users, pending, recovered):
    new = [k for k in users if k not in state['sources']]
    changed = False
    if new and state['status'] not in ('completed', 'cancelled', 'partial'):
        state['pending_sources'].extend(new)
        state['sources'].update(users)
        changed = True
    if recovered or pending:
        unknown = sorted((set(state['unknown']) | set(pending)) - set(state['reviewed_calls']))
        if unknown != state['unknown'] or state != original:
            state['unknown'] = unknown
            changed = True
    return changed
