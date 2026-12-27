"""Bounded JSON records for a single, ordered external interaction."""
import json

LIMIT = 16 * 1024 * 1024
FIELDS = {
    'open': {'policy', 'tools'}, 'ready': set(), 'history': {'messages'}, 'user_message': {'content'},
    'assistant_message': {'content'}, 'tool_calls': {'calls'}, 'tool_results': {'results'},
    'cancel': set(), 'close': set(), 'closed': set(), 'error': {'reason'},
}


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('expected nonempty interaction identifier')
    return value


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate interaction field')
    return result


def validate(row):
    if not isinstance(row, dict) or not isinstance(row.get('type'), str):
        raise ValueError('invalid interaction record')
    kind = row['type']
    if kind not in FIELDS or set(row) != FIELDS[kind] | {'type', 'request_id'}:
        raise ValueError('unknown interaction fields')
    _text(row['request_id'])
    if kind == 'history' and (not isinstance(row['messages'], list) or not row['messages']):
        raise ValueError('expected nonempty history')
    for key in ('policy', 'content', 'reason'):
        if key in row and not isinstance(row[key], str):
            raise ValueError('invalid interaction text')
    for key, shape in (
        ('calls', {'id': str, 'name': str, 'arguments': dict}),
        ('tools', {'name': str, 'description': str, 'parameters': dict}),
        ('results', {'id': str, 'content': str, 'is_error': bool, 'terminate': bool}),
    ):
        if key not in row:
            continue
        items = row[key]
        if not isinstance(items, list) or not items:
            raise ValueError('empty interaction collection')
        seen: set[str] = set()
        for item in items:
            if not isinstance(item, dict) or set(item) != set(shape) or any(
                    not isinstance(item[k], t) for k, t in shape.items()):
                raise ValueError('invalid interaction item')
            if 'name' in item:
                _text(item['name'])
            ident = _text(item.get('id', item.get('name')))
            if ident in seen:
                raise ValueError('duplicate interaction identity')
            seen.add(ident)
    return row


def send(stream, kind, request_id, **payload):
    row = validate(dict(type=kind, request_id=request_id, **payload))
    raw = json.dumps(row, allow_nan=False).encode() + b'\n'
    if len(raw) > LIMIT:
        raise ValueError('interaction frame too large')
    stream.write(raw)
    stream.flush()


def receive(stream, *expected):
    raw = stream.readline(LIMIT + 1)
    if len(raw) > LIMIT or not raw.endswith(b'\n'):
        raise ValueError('broken interaction framing')
    row = validate(json.loads(raw, object_pairs_hook=_unique))
    json.dumps(row, allow_nan=False)
    if row['type'] not in expected:
        raise ValueError('unexpected interaction state: ' + row['type'])
    return row
