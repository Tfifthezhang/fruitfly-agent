"""Reconcile explicit claims without assigning meaning to free-form prose."""
import re
from ...transitions import ITEM_ID


CLAIM = re.compile(rf'\[\[(completed|verified|accepted):({ITEM_ID})\]\]')
CITATION = re.compile(r'(?<![\w/])session:[0-9]+\b')


def audit(view, text):
    items = {i['id']: i for i in view['items']}
    cited = {r['source'] for i in items.values() for r in i['evidence']}
    issues = []
    for claim, key in CLAIM.findall(text):
        item = items.get(key, {})
        valid = item.get('status') == 'completed'
        if claim == 'verified':
            valid = valid and item.get('check', {}).get('status') == 'passed'
        if claim == 'accepted':
            valid = valid and item.get('acceptance') == 'accepted'
        if not valid:
            issues.append(claim + ':' + key)
    unsupported = set(CITATION.findall(text)) - cited - set(view['sources'])
    return dict(unsupported_claims=issues[:16], unbound_sources=sorted(unsupported)[:16],
                pending_sources=view['pending_sources'][:10], unknown=view['unknown'][:10],
                outstanding=[i['id'] for i in items.values() if not i.get('response_only')
                             and i['status'] in ('pending', 'in_progress', 'reviewing',
                                                 'needs_revision', 'interrupted')][:10],
                unchecked=[i['id'] for i in items.values() if i.get('check', {}).get('unchecked')][:10])
