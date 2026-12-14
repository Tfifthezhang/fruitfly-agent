"""Compare a cited tool response with predeclared literals."""
from hashlib import sha256
import json


def matches(text, item):
    if digest := item.get('expected_text_sha256'):
        return sha256(text.encode()).hexdigest() == digest

    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('ambiguous object')
        return obj

    try:
        actual = json.loads(text, object_pairs_hook=unique)
        expected = json.loads(item['expected_json'])
        if not isinstance(actual, dict) or not expected.keys() <= actual.keys():
            return False
        selected = {k: actual[k] for k in expected}
        return json.dumps(selected, sort_keys=True, allow_nan=False) == item['expected_json']
    except (ValueError, RecursionError):
        return False


def verify(item, requirements, constraints, read, limit):
    evidence = item['evidence']
    required = item['required_tools']
    missing = sorted(set(required) - {r['tool'] for r in evidence})
    status = 'unavailable' if not evidence else 'failed' if missing else 'passed'
    scope = 'successful execution only'
    matched = None
    if item.get('expected_text_sha256') or item.get('expected_json'):
        scope = 'execution and cited result comparison'
        if status == 'passed':
            matched = next((r['source'] for r in evidence if (not required or r['tool'] in required)
                            and matches(read(r), item)), None)
            if not matched:
                status = 'failed'
    return dict(status=status, coverage='partial' if requirements or constraints else 'declared_checks',
                verifier='evidence_based', scope=scope, missing_tools=missing, matched_source=matched,
                sources=[r['source'] for r in evidence[:limit]], unchecked=[*requirements, *constraints])
