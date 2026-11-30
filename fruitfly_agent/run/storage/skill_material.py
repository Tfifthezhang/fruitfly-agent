"""Materialize a verified Skill package in the active execution environment."""
from base64 import b64decode
from pathlib import PurePosixPath


def prepare_skill_material(target, environment, identity, *, artifacts=None):
    entries = target.validate_documents(target.list_entries())
    selected = next((entry for entry in entries if entry['id'] == identity), None)
    if selected is None:
        raise ValueError('installed Skill is unavailable')
    files = dict(selected['references'])
    files.update({name: b64decode(encoded, validate=True)
                  for name, encoded in selected.get('bundled_files', {}).items()})
    if selected.get('bundled_artifacts'):
        if artifacts is None:
            raise ValueError('installed Skill bundled artifacts require an artifact store')
        files.update({name: artifacts.read_bytes(ref)
                      for name, ref in selected['bundled_artifacts'].items()})
    files['SKILL.md'] = selected['body']
    created = environment.create_temp_dir('skill-')
    if not created.is_ok:
        raise ValueError('active environment could not prepare a Skill directory')
    directory = created.unwrap()
    try:
        for name, content in sorted(files.items()):
            path = str(PurePosixPath(directory) / name)
            result = environment.write_file(path, content)
            if not result.is_ok:
                raise ValueError(f'could not prepare Skill resource {name}')
    except (OSError, ValueError):
        environment.remove(directory, recursive=True)
        raise
    return f'Prepared {len(files)} files in the active execution environment at {directory}'
