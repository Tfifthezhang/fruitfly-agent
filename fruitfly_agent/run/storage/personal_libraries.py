"""User-published collections with no workspace maintenance cursors."""
import json
import os
from pathlib import Path
from typing import Callable
from tempfile import NamedTemporaryFile

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from .artifacts import DataArtifactStore
from .markdown_memory import MarkdownMemoryStore
from .retained_state import RetainedStateStore


class PromotionQueueStore:
    """Bounded cross-project candidate queue under ~/.fruitfly/state/promotion_queue.json."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def read(self) -> dict:
        if not self.path.is_file():
            return {'schema_version': 1, 'candidates': [], 'consumed': []}
        data = json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            return {'schema_version': 1, 'candidates': [], 'consumed': []}
        return {
            'schema_version': 1,
            'candidates': list(data.get('candidates', ())),
            'consumed': list(data.get('consumed', ())),
        }

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        payload = canonical_json(data)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
            temp = Path(stream.name)
            try:
                stream.write(payload.encode('utf-8'))
                stream.flush()
                os.fsync(stream.fileno())
            except Exception:
                temp.unlink(missing_ok=True)
                raise
        os.replace(temp, self.path)

    def enqueue(self, entries: list[dict], *, workspace_key: str) -> int:
        if not entries:
            return 0
        state = self.read()
        seen = {(row['id'], row['workspace_key']) for row in state['candidates']}
        consumed = set(state['consumed'])
        added = 0
        for entry in entries:
            digest = content_hash(canonical_json(entry))[7:31]
            key = (entry['id'], workspace_key)
            if key in seen or digest in consumed:
                continue
            state['candidates'].append({
                'id': entry['id'],
                'digest': digest,
                'workspace_key': workspace_key,
                'kind': entry['kind'],
                'subject': entry['subject'],
                'description': entry['description'],
                'applicability': entry['applicability'],
                'body': entry['body'],
            })
            seen.add(key)
            added += 1
        if added:
            state['candidates'] = state['candidates'][-128:]
            self._write(state)
        return added

    def due(self, *, threshold: int) -> list[dict]:
        state = self.read()
        candidates = state['candidates']
        if not candidates:
            return []
        if len(candidates) >= threshold:
            return candidates
        if any(row.get('kind') == 'profile' for row in candidates):
            return candidates
        workspaces_by_kind: dict[str, set[str]] = {}
        for row in candidates:
            workspaces_by_kind.setdefault(row['kind'], set()).add(row['workspace_key'])
        if any(len(keys) >= 2 for keys in workspaces_by_kind.values()):
            return candidates
        return []

    def mark_consumed(self, candidates: list[dict]) -> None:
        if not candidates:
            return
        state = self.read()
        digests = {row['digest'] for row in candidates}
        state['candidates'] = [row for row in state['candidates'] if row['digest'] not in digests]
        consumed = list(dict.fromkeys([*state['consumed'], *sorted(digests)]))[-512:]
        state['consumed'] = consumed
        self._write(state)


class PersonalLibraries:
    def __init__(self, root):
        root = Path(root)
        artifacts = DataArtifactStore(root / 'state' / 'artifacts')
        self.stores = {
            'memory': MarkdownMemoryStore(root / 'state' / 'memory', artifacts, directory=root / 'memory', scope='user'),
            'skill': RetainedStateStore(root / 'state' / 'skills', artifacts),
        }
        self.source_loaders: dict[str, Callable] = {}
        self.root = root
        self.promotion_queue = PromotionQueueStore(root / 'state' / 'promotion_queue.json')

    def snapshot(self, *, source_loaders=None):
        result = {}
        for store in self.stores.values():
            for key, reference in store.read()['libraries'].items():
                if key == MarkdownMemoryStore.index_key:
                    continue
                if key in result:
                    raise ValueError('personal libraries have conflicting owners')
                result[key] = store.artifacts.read_text(reference)
        for key, load in (self.source_loaders if source_loaders is None else source_loaders).items():
            result[key] = canonical_json(load(self.root, result.get(key)))
        return result

    def publish(self, target, entry):
        store = self.stores[target.kind]
        def update(state):
            reference = state['libraries'].get(target.library_id)
            current = json.loads(store.artifacts.read_text(reference)) if reference else []
            entries = {row['id']: row for row in current}
            entries[entry['id']] = entry
            documents = canonical_json(target.validate_documents(list(entries.values())))
            state['libraries'][target.library_id] = store.artifacts.put_text(documents).artifact_id
        store.mutate(update)


def project_documents(documents, personal):
    """Remove exact user-published entries before updating project state."""
    if not personal:
        return documents
    shared = {entry['id']: entry for entry in json.loads(personal)}
    local = []
    for entry in json.loads(documents):
        if entry['id'] not in shared:
            local.append(entry)
        elif entry != shared[entry['id']]:
            raise ValueError('personal document changes require explicit user publication')
    return canonical_json(local)
