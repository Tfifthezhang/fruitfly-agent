"""Task-owned projection. Consumers never traverse persisted records."""

def current_work(state):
    for status in ('interrupted', 'in_progress', 'reviewing', 'needs_revision', 'pending'):
        for item in state['items']:
            if item['status'] == status:
                return item
    return None


def focus_view(service, limit, review=None):
    state = service.snapshot()
    if state.get('status') in (None, 'completed', 'cancelled', 'partial'):
        return None
    data = {k: state[k] for k in ('revision', 'status', 'pending_sources', 'unknown', 'objective',
                                  'constraints', 'requirements')}
    done = {'completed', 'cancelled', 'superseded'}
    items = sorted(state['items'], key=lambda i: (i['status'] in done, i['status'] == 'pending'))
    data['items'] = [dict(id=i['id'], status=i['status'], description=i['description'], note=i['note'],
                          response_only=i.get('response_only', False), requires_check=i['requires_check'], check=i.get('check', {}).get('status'),
                          dependencies=i['dependencies']) for i in items if i['status'] not in done]
    data['last_report'] = [state['last_report']] if state.get('last_report') else []
    item = current_work(state)
    if item:
        data['current_task'] = dict(id=item['id'], status=item['status'])
    if review:
        data['review'] = review
    if item and 'started_after' in item and item['status'] in ('interrupted', 'in_progress', 'reviewing'):
        data['observed_evidence'] = service.index.observed(item['started_after'], limit)[1]
        data['available_evidence'] = [] if data['observed_evidence'] else service.index.recent(limit)
    else:
        data['available_evidence'] = service.index.recent(limit)
    data['submitted_evidence'] = [r['source'] for i in items for r in i['evidence']][-limit:]
    return data
