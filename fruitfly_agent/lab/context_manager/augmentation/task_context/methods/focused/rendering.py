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

    for key, value in [('objective', view['objective']), ('usage', settings['usage'])]:
        out[key] = value
        if not fits():
            del out[key]
            omitted = True
    for key in ('pending_sources', 'unknown', 'constraints', 'requirements', 'items',
                'last_report', 'available_evidence', 'submitted_evidence'):
        for index, value in enumerate(view[key]):
            if key == 'items' and index >= settings['max_visible_items']:
                omitted = True
                break
            out.setdefault(key, []).append(value)
            if not fits():
                out[key].pop()
                if not out[key]:
                    del out[key]
                omitted = True
    if not omitted:
        del out['omitted']
    return encode()
