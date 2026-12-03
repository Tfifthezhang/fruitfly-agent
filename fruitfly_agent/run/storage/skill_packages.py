"""Preview and atomically publish a local Skill directory into the retained Skill library."""
from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash


@dataclass(frozen=True)
class SkillInstallPreview:
    confirmation: str
    message: str


def _offload_bundled(store, entries, *, write: bool):
    result = []
    for entry in entries:
        bundled = entry.get('bundled_files', {})
        if not bundled:
            result.append(entry)
            continue
        artifacts = dict(entry.get('bundled_artifacts', {}))
        for name, encoded in bundled.items():
            raw = b64decode(encoded, validate=True)
            artifacts[name] = store.artifacts.put_bytes(raw).artifact_id if write else ('sha256:' + sha256(raw).hexdigest())
        updated = {key: value for key, value in entry.items() if key != 'bundled_files'}
        updated['bundled_artifacts'] = artifacts
        result.append(updated)
    return result


def install_skill(store, target, workspace, source, confirmation, admit, checksum=None, *, scope, seed, source_root=None):
    if any(ord(character) < 32 or ord(character) == 127 for character in source):
        raise ValueError('Skill source contains terminal control characters')
    if '://' in source:
        raise ValueError('Remote URLs must be fetched and prepared locally via /skill-creator')
    directory = workspace / Path(source).expanduser()

    def prepare(state, *, write=False):
        parent = state['libraries'].get(target.library_id)
        current = store.artifacts.read_text(parent) if parent else seed
        existing = json.loads(current)
        entries = _offload_bundled(store, admit(existing, directory, source=None, revision=None), write=write)
        added = {entry['id'] for entry in entries} - {entry['id'] for entry in existing}
        collisions = added & {entry['id'] for entry in target.list_entries()}
        if collisions:
            raise ValueError('Skill identity already visible: ' + ', '.join(sorted(collisions)))
        content = canonical_json(target.validate_documents(list(entries)))
        digest = content_hash(canonical_json({'base': content_hash(current), 'content': content, 'scope': scope}))[7:]
        return content, digest, ', '.join(sorted(added))

    if confirmation is None:
        _, digest, names = prepare(store.read(), write=False)
        message = f'Install {names} from {directory} into {store.root}. Confirm with {digest}'
        return SkillInstallPreview(digest, message)

    created = []

    def publish(state):
        _, digest, _ = prepare(state, write=False)
        if digest != confirmation:
            raise ValueError('Skill source or installed library changed after preview')
        materialized, _, _ = prepare(state, write=True)
        if source_root is not None and target.source_files is not None:
            from .source_tree import publish_tree
            existing_ids = {entry['id'] for entry in json.loads(store.artifacts.read_text(state['libraries'][target.library_id]))} if target.library_id in state['libraries'] else {entry['id'] for entry in json.loads(seed)}
            for entry in json.loads(materialized):
                if entry['id'] not in existing_ids:
                    files = target.source_files(entry, store.artifacts.read_bytes)
                    path = publish_tree(source_root, entry['name'], files)
                    created.append((path, files))
        state['libraries'][target.library_id] = store.artifacts.put_text(materialized).artifact_id

    try:
        store.mutate(publish)
    except BaseException:
        import shutil
        for path, files in reversed(created):
            actual = {entry.relative_to(path).as_posix(): entry.read_bytes() for entry in path.rglob('*') if entry.is_file() and not entry.is_symlink()}
            if actual == files and not any(entry.is_symlink() for entry in path.rglob('*')):
                shutil.rmtree(path)
        raise
    return 'Skill saved; the next task will load the updated library'
