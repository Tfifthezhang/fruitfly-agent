"""Fit whole fields into the request, including the omission notice."""
import json


def render(view, settings):
    budget = settings['max_context_tokens']
    out = dict(revision=view['revision'], status=view['status'], omitted='Use get_plan')
    omitted = False

    def encode():
        return json.dumps(out, ensure_ascii=False, separators=(',', ':'))

    def fits():
        return len(encode().encode()) <= budget

    for key in ('current_task', 'review', 'observed_evidence', 'pending_sources', 'unknown',
                'objective', 'constraints', 'requirements', 'items', 'available_evidence',
                'submitted_evidence', 'last_report', 'usage'):
        value = settings['usage'] if key == 'usage' else view.get(key)
        if value is None:
            continue
        if isinstance(value, list):
            for index, entry in enumerate(value):
                if key == 'items' and index >= settings['max_visible_items']:
                    omitted = True
                    break
                out.setdefault(key, []).append(entry)
                if not fits():
                    out[key].pop()
                    if not out[key]:
                        del out[key]
                    omitted = True
            continue
        out[key] = value
        if not fits():
            del out[key]
            omitted = True
    if not omitted:
        del out['omitted']
    return encode()
