"""Portable text Skill packages; external sources implement this public seam."""
import base64
import binascii
from dataclasses import dataclass
from typing import Protocol
import re
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash


@dataclass(frozen=True)
class SkillPackage:
    entries: tuple[dict, ...]
    source: str
    revision: str
    dependencies: tuple[str, ...] = ()


class SkillPackageSource(Protocol):
    def load(self) -> SkillPackage: ...


_STANDARD_FIELDS = frozenset({'license', 'compatibility', 'metadata', 'allowed-tools'})


def _validate_metadata(meta):
    if not isinstance(meta, dict) or not set(meta) <= _STANDARD_FIELDS:
        raise ValueError('unsupported Skill metadata')
    for key, value in meta.items():
        if key == 'metadata':
            if not isinstance(value, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                                    for k, v in value.items()):
                raise ValueError('Skill metadata must map strings to strings')
        elif not isinstance(value, str) or not value.strip() or (key == 'compatibility' and len(value) > 500):
            raise ValueError('unsupported Skill metadata value for ' + key)
    return meta


def validate_skills(entries):
    if not isinstance(entries, list) or len(entries) > 128:
        raise ValueError('Skill library requires at most 128 entries')
    identities = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - {'standard_metadata', 'bundled_files', 'bundled_artifacts'} != {'id', 'name', 'description', 'body', 'references', 'origin', 'disabled'}:
            raise ValueError('invalid Skill fields')
        if (not isinstance(entry['id'], str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', entry['id'])
                or entry['id'] in identities or not isinstance(entry['name'], str) or not entry['name'].strip() or type(entry['disabled']) is not bool):
            raise ValueError('invalid or duplicate Skill identity')
        identities.add(entry['id'])
        for key, limit in (('description', 4000), ('body', 131072)):
            if not isinstance(entry[key], str) or not entry[key].strip() or len(entry[key]) > limit:
                raise ValueError('invalid Skill ' + key)
        if not isinstance(entry['references'], dict) or len(entry['references']) > 512:
            raise ValueError('invalid Skill references')
        from pathlib import PurePosixPath
        for name, text in entry['references'].items():
            if not isinstance(name, str):
                raise ValueError('unsupported Skill reference')
            path = PurePosixPath(name)
            if (not isinstance(name, str) or path.is_absolute() or '..' in path.parts
                    or str(path) != name or '%' in name or '\\' in name or name == 'SKILL.md'
                    or path.suffix not in {'.md', '.txt'} or not isinstance(text, str) or len(text) > 512000):
                raise ValueError('unsupported Skill reference')
        bundled = entry.get('bundled_files', {})
        if not isinstance(bundled, dict) or len(bundled) > 16384:
            raise ValueError('invalid Skill bundled files')
        for name, encoded in bundled.items():
            path = PurePosixPath(name)
            if (path.is_absolute() or not path.parts or path.parts[0] in {'.git', '.fruitfly'}
                    or path.name in {'SKILL.md', '.env', 'secrets.env'}
                    or '..' in path.parts or str(path) != name or '%' in name or '\\' in name
                    or name in entry['references'] or any(ord(character) < 32 for character in name)
                    or not isinstance(encoded, str) or len(encoded) > 14_000_000):
                raise ValueError('invalid Skill bundled path or file')
            try:
                base64.b64decode(encoded, validate=True)
            except binascii.Error as exc:
                raise ValueError('invalid Skill bundled file encoding') from exc
        bundled_refs = entry.get('bundled_artifacts', {})
        if not isinstance(bundled_refs, dict) or len(bundled_refs) > 16384:
            raise ValueError('invalid Skill bundled artifacts')
        for name, digest in bundled_refs.items():
            path = PurePosixPath(name)
            if (path.is_absolute() or not path.parts or path.parts[0] in {'.git', '.fruitfly'}
                    or path.name in {'SKILL.md', '.env', 'secrets.env'}
                    or '..' in path.parts or str(path) != name or '%' in name or '\\' in name
                    or name in entry['references'] or name in bundled
                    or any(ord(character) < 32 for character in name)
                    or not isinstance(digest, str) or not re.fullmatch(r'sha256:[a-f0-9]{64}', digest)):
                raise ValueError('invalid Skill bundled artifact reference')
        _validate_metadata(entry.get('standard_metadata', {}))
        origin = entry['origin']
        if (not isinstance(origin, dict) or set(origin) != {'source', 'revision', 'digest', 'license'}
                or any(not isinstance(v, str) or not v for v in origin.values())
                or not re.fullmatch(r'sha256:[a-f0-9]{64}', origin['digest'])):
            raise ValueError('invalid Skill provenance')
    # Keep original values isolated from a caller that edits its package after admission.
    import json
    result = json.loads(canonical_json(entries))
    if len(canonical_json(result).encode()) > 120_000_000:
        raise ValueError('Skill package exceeds its byte budget')
    return result


_PORTABLE_META_KEYS = frozenset({'name', 'description', 'disable-model-invocation', 'version',
                                 'user-invocable', 'argument-hint', 'author', 'tags', 'globs',
                                 'model', 'context', 'agent'})


def package_entry(skill, references, source, revision, license, *, bundled_files=None):
    metadata = {}
    if skill.source_text.startswith('---'):
        import yaml
        parts = skill.source_text.split('---', 2)
        meta = yaml.safe_load(parts[1]) if len(parts) == 3 else None
        if (not isinstance(meta, dict) or set(meta) - _PORTABLE_META_KEYS - _STANDARD_FIELDS
                or ('disable-model-invocation' in meta and type(meta['disable-model-invocation']) is not bool)):
            raise ValueError('unsupported Skill metadata or dependency declaration')
        raw_standard = {key: meta[key] for key in _STANDARD_FIELDS if key in meta}
        if isinstance(raw_standard.get('metadata'), dict):
            raw_standard['metadata'] = {
                k: (v if isinstance(v, str) else ', '.join(str(item) for item in v) if isinstance(v, list) else str(v))
                for k, v in raw_standard['metadata'].items()
            }
        metadata = _validate_metadata(raw_standard)
    origin_content = {'text': skill.source_text, 'references': references}
    if bundled_files:
        origin_content['bundled_files'] = bundled_files
    return {'id': skill.name, 'name': skill.name, 'description': skill.description,
        'body': skill.content.strip(), 'references': references, 'disabled': skill.disable_model_invocation,
        **({'standard_metadata': metadata} if metadata else {}),
        **({'bundled_files': bundled_files} if bundled_files else {}),
        'origin': {'source': source, 'revision': revision,
            'digest': content_hash(canonical_json(origin_content)), 'license': metadata.get('license', license)}}


def source_files(entry, read_artifact):
    """Render one validated package as portable source files."""
    import yaml
    entry = validate_skills([entry])[0]
    metadata = {'name': entry['name'], 'description': entry['description'],
                'disable-model-invocation': entry['disabled'], **entry.get('standard_metadata', {})}
    result = {'SKILL.md': ('---\n' + yaml.safe_dump(metadata, sort_keys=False) + '---\n\n' + entry['body']).encode()}
    result.update({name: text.encode() for name, text in entry['references'].items()})
    result.update({name: base64.b64decode(data, validate=True) for name, data in entry.get('bundled_files', {}).items()})
    result.update({name: read_artifact(reference) for name, reference in entry.get('bundled_artifacts', {}).items()})
    return result
