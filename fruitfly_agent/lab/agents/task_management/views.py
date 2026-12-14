"""Task-owned projection. Consumers never traverse persisted records."""

def focus_view(service, limit):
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
    data['available_evidence'] = service.index.recent(limit)
    data['submitted_evidence'] = [r['source'] for i in items for r in i['evidence']][-limit:]
    return data
