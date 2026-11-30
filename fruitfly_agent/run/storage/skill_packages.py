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


def install_skill(store, target, workspace, source, confirmation, admit, checksum=None, *, scope, seed):
    if any(ord(character) < 32 or ord(character) == 127 for character in source):
        raise ValueError('Skill source contains terminal control characters')
    if '://' in source:
        raise ValueError('Remote URLs must be fetched and prepared locally via the skill-installer skill')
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

    def publish(state):
        _, digest, _ = prepare(state, write=False)
        if digest != confirmation:
            raise ValueError('Skill source or installed library changed after preview')
        materialized, _, _ = prepare(state, write=True)
        state['libraries'][target.library_id] = store.artifacts.put_text(materialized).artifact_id

    store.mutate(publish)
    return 'Skill saved; the next task will load the updated library'
