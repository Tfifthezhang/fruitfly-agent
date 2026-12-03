"""Validate an explicitly selected frozen system without personal fallback."""
from hashlib import sha256
import json
from pathlib import Path


def validate_system_bundle(directory: Path) -> Path:
    directory = directory.resolve()
    record = json.loads((directory / 'snapshot.json').read_text(encoding='utf-8'))
    if not isinstance(record, dict) or record.get('schema_version') != 1:
        raise ValueError('unsupported frozen system snapshot')
    checks = [('config.yaml', record.get('config_sha256'))]
    if 'model_catalog_sha256' in record:
        checks.append(('models.yaml', record['model_catalog_sha256']))
    checks.extend(record.get('model_resources', {}).items())
    for entry in record.get('resources', []):
        checks.append((entry['path'], entry['sha256']))
    for relative, expected in checks:
        path = directory / relative
        if path.is_symlink() or not path.resolve().is_relative_to(directory):
            raise ValueError('frozen resource escapes its system bundle')
        if sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('frozen resource hash mismatch: ' + relative)
    return directory / 'config.yaml'
