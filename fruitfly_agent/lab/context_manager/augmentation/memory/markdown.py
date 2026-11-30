"""Canonical retained note Markdown and editable plain-text admission."""
import json
import re

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash


class MemoryMarkdownCodec:
    @staticmethod
    def identity(name: str, scope: str) -> str:
        return 'memory-' + content_hash(scope + ':' + name)[7:31]

    def decode(self, name: str, scope: str, text: str):
        if not text.strip():
            return None
        if text.startswith('---\n'):
            header, delimiter, body = text[4:].partition('\n---\n')
            if not delimiter:
                raise ValueError(f'incomplete memory metadata: {name}')
            entry = json.loads(header)
        else:
            body = text
            label = name.removesuffix('.md')[:1000]
            entry = {'id': self.identity(name, scope), 'kind': 'reference', 'scope': scope,
                'subject': label, 'description': label,
                'applicability': 'Current workspace.' if scope == 'project' else 'Personal guidance.',
                'status': 'active', 'supersedes': [], 'observed_at': 'local file',
                'provenance': {'session_id': 'local-file', 'message_ids': [name], 'basis': 'explicit'}}
        if (not isinstance(entry, dict) or not isinstance(entry.get('id'), str)
                or not re.fullmatch(r'memory-[a-zA-Z0-9_-]+', entry['id'])):
            raise ValueError(f'invalid memory identity: {name}')
        return {**entry, 'body': body.removesuffix('\n')}

    @staticmethod
    def encode(entry) -> str:
        metadata = {key: value for key, value in entry.items() if key != 'body'}
        return '---\n' + canonical_json(metadata) + '\n---\n' + entry['body'] + '\n'


LAYER_TITLES = {
    'profile': 'Profile Memory',
    'preference': 'Preferences',
    'feedback': 'Feedback',
    'project': 'Project Memory',
    'reference': 'References',
}
_ID_COMMENT = re.compile(r'^(.*?)\s*<!--\s*fruitfly-id:\s*(memory-[a-zA-Z0-9_-]+)\s*-->\s*$')
_APPLICABILITY_LINE = re.compile(r'^\*Applicability:\s*(.+?)\*\s*$')
_FOOTER_LINE = re.compile(r'^>\s*(?:适用范围|Applicability)[：:]\s*(.*?)\s*(?:<!--\s*fruitfly-id:\s*(memory-[a-zA-Z0-9_-]+)\s*-->)?\s*$')


class LayeredMemoryCodec:
    """Render and parse human-editable per-layer Markdown documents."""

    kinds = tuple(LAYER_TITLES)

    @staticmethod
    def filename_for(kind: str) -> str:
        if kind not in LAYER_TITLES:
            raise ValueError(f'unsupported memory layer: {kind}')
        return kind + '.md'

    @staticmethod
    def encode_layer(kind: str, entries: list[dict]) -> str:
        if kind not in LAYER_TITLES:
            raise ValueError(f'unsupported memory layer: {kind}')
        active = sorted(
            (entry for entry in entries if entry.get('kind') == kind and entry.get('status', 'active') == 'active'),
            key=lambda entry: entry['id'],
        )
        if not active:
            return ''
        blocks = [f'# {LAYER_TITLES[kind]}']
        for entry in active:
            subject = ' '.join(entry['subject'].split())
            applicability = ' '.join(entry['applicability'].split())
            body = entry['body'].rstrip('\n')
            blocks.append(f"## {subject}\n{body}\n\n> 适用范围：{applicability} <!-- fruitfly-id: {entry['id']} -->")
        return '\n\n'.join(blocks) + '\n'

    def decode_file(self, filename: str, scope: str, text: str, known: dict[str, dict] | None = None) -> list[dict]:
        if not text.strip():
            return []
        if text.startswith('---\n'):
            single = MemoryMarkdownCodec().decode(filename, scope, text)
            return [single] if single is not None else []
        stem = filename.removesuffix('.md')
        file_kind = stem if stem in LAYER_TITLES else None
        default_kind = file_kind or 'reference'
        default_applicability = 'Current workspace.' if scope == 'project' else 'Personal guidance.'
        sections = self._split_sections(text)
        known = known or {}
        if not sections:
            body = self._strip_title(text).strip()
            if not body:
                return []
            label = stem[:1000]
            return [{
                'id': MemoryMarkdownCodec.identity(filename, scope),
                'kind': default_kind,
                'scope': scope,
                'subject': label,
                'description': label,
                'applicability': default_applicability,
                'status': 'active',
                'supersedes': [],
                'observed_at': 'local file',
                'provenance': {'session_id': 'local-file', 'message_ids': [filename], 'basis': 'explicit'},
                'body': body,
            }]
        entries = []
        for index, (heading, raw_body) in enumerate(sections):
            match = _ID_COMMENT.match(heading)
            if match:
                subject = match.group(1).strip()[:1000]
                identity = match.group(2)
            else:
                subject = heading.strip()[:1000]
                identity = None
            applicability, footer_id, body = self._extract_metadata(raw_body, default_applicability)
            if identity is None:
                identity = footer_id or ('memory-' + content_hash(f'{scope}:{filename}:{index}:{subject}')[7:31])
            if not body:
                continue
            existing = known.get(identity)
            if existing is not None:
                subject = subject or existing['subject']
                description = existing['description'] if subject == existing['subject'] else subject
                entries.append({
                    **existing,
                    'id': identity,
                    'kind': file_kind or existing['kind'],
                    'scope': scope,
                    'subject': subject,
                    'description': description,
                    'applicability': applicability,
                    'status': 'active',
                    'body': body,
                })
            else:
                subject = subject or stem[:1000]
                entries.append({
                    'id': identity,
                    'kind': default_kind,
                    'scope': scope,
                    'subject': subject,
                    'description': subject,
                    'applicability': applicability,
                    'status': 'active',
                    'supersedes': [],
                    'observed_at': 'local file',
                    'provenance': {'session_id': 'local-file', 'message_ids': [filename], 'basis': 'explicit'},
                    'body': body,
                })
        return entries

    @staticmethod
    def _strip_title(text: str) -> str:
        lines = text.splitlines()
        if lines and lines[0].startswith('# ') and not lines[0].startswith('## '):
            return '\n'.join(lines[1:])
        return text

    @staticmethod
    def _split_sections(text: str) -> list[tuple[str, str]]:
        sections: list[tuple[str, str]] = []
        current_heading: str | None = None
        current_lines: list[str] = []
        fence: str | None = None
        for line in text.splitlines():
            stripped = line.lstrip()
            if stripped.startswith(('```', '~~~')):
                marker = stripped[:3]
                if fence is None:
                    fence = marker
                elif fence == marker:
                    fence = None
            if fence is None and line.startswith('## '):
                if current_heading is not None:
                    sections.append((current_heading, '\n'.join(current_lines)))
                current_heading = line[3:].strip()
                current_lines = []
                continue
            if current_heading is not None:
                current_lines.append(line)
        if current_heading is not None:
            sections.append((current_heading, '\n'.join(current_lines)))
        return sections

    @staticmethod
    def _extract_metadata(raw_body: str, default: str) -> tuple[str, str | None, str]:
        lines = raw_body.splitlines()
        while lines and not lines[0].strip():
            lines.pop(0)
        applicability = default
        identity = None
        if lines:
            match = _APPLICABILITY_LINE.match(lines[0])
            if match:
                applicability = match.group(1).strip()[:1000] or default
                lines.pop(0)
                while lines and not lines[0].strip():
                    lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            footer = _FOOTER_LINE.match(lines[-1])
            if footer:
                applicability = footer.group(1).strip()[:1000] or applicability
                identity = footer.group(2)
                lines.pop()
            else:
                trailing = _ID_COMMENT.match(lines[-1])
                if trailing and not trailing.group(1).strip():
                    identity = trailing.group(2)
                    lines.pop()
        while lines and not lines[-1].strip():
            lines.pop()
        return applicability, identity, '\n'.join(lines)
