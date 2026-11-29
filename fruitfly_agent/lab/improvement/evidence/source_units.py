"""Decode granted event bodies without exposing provenance coordinates as content."""
from dataclasses import dataclass
import hashlib
import json
import re


@dataclass(frozen=True)
class SourceUnit:
    event_id: str
    kind: str
    tool_name: str | None
    text: str
    path: str
    artifact_id: str
    start: int
    end: int
    call_id: str | None = None
    is_error: bool | None = None
    call_scope: str = ''


def read_source_unit(record, event, read):
    """Read one exact body; never follow an original-source external locator."""
    body = bool(event.get('body_path'))
    path = event.get('body_path') if body else event.get('source_path')
    identity = event.get('body_artifact_id') if body else event.get('artifact_id')
    granted = {r.path: r.artifact_id for r in record.artifacts}
    if path not in granted or granted[path] != identity:
        raise ValueError('event body is outside the execution grant')
    data = read(identity)
    if 'sha256:' + hashlib.sha256(data).hexdigest() != identity:
        raise ValueError('event body identity mismatch')
    text = data.decode('utf-8')
    start, end = (0, len(text)) if body else (event.get('start'), event.get('end'))
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise ValueError('event body interval is invalid')
    content = text[start:end]
    if not body:
        row = json.loads(content)
        message = row.get('message', {})
        blocks = message.get('content', [])
        if event['kind'] == 'toolCall':
            matches = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'toolCall'
                       and b.get('id') == event.get('tool_call_id')]
            if len(matches) != 1:
                raise ValueError('event call has no unique content block')
            block = matches[0]
            if block.get('input_truncated') or block.get('body_path'):
                raise ValueError('event requires its complete argument body')
            value = block.get('input')
            content = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        elif event['kind'] == 'toolResult':
            if row.get('text_truncated'):
                raise ValueError('event requires its complete result body')
            if isinstance(blocks, str):
                content = blocks
            else:
                content = ''.join(b.get('text', '') for b in blocks
                                  if isinstance(b, dict) and b.get('type') == 'text')
        elif event.get('terminal_record'):
            content = json.dumps(row.get('data', {}), ensure_ascii=False)
        else:
            raise ValueError('unsupported semantic evidence event')
    if event['kind'] == 'toolResult' and re.search(
            r'\n\n\[(?:Showing lines \d+-\d+ of \d+\. Full output:|Output truncated;|output truncated; full output)', content):
        raise ValueError('runtime output is truncated; complete output requires an explicit grant')
    return SourceUnit(event['event_id'], event['kind'], event.get('tool_name'),
                      content, path, identity, start, end, event.get('tool_call_id'), event.get('is_error'),
                      event.get('artifact_id', ''))
