"""Project human-editable layered Markdown over atomic retained records."""
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from fruitfly_agent.lab.catalog import LayeredMemoryCodec, MemoryMarkdownCodec
from .retained_state import RetainedStateStore


class MarkdownMemoryStore(RetainedStateStore):
    """Store atomic records in state/ and materialize per-layer Markdown in memory/."""

    library_key = 'memory-library'
    index_key = 'memory-file-index'

    def __init__(self, root, artifacts, *, directory, scope='project', snapshot_directory=None, source_files=None):
        super().__init__(root, artifacts, snapshot_directory=snapshot_directory)
        self.directory = Path(directory)
        self.source_files = source_files
        self.scope = scope
        self.codec = LayeredMemoryCodec()
        self.legacy_codec = MemoryMarkdownCodec()
        self._layer_filenames = {self.codec.filename_for(kind) for kind in self.codec.kinds}

    def _entries(self, value, key):
        reference = value['libraries'].get(key)
        return json.loads(self.artifacts.read_text(reference)) if reference else {}

    def _normalized_index(self, raw):
        if isinstance(raw, dict) and 'files' in raw and 'retired' in raw:
            return dict(raw['files']), dict(raw['retired'])
        legacy = raw if isinstance(raw, dict) else {}
        return {name: meta for name, meta in legacy.items() if isinstance(meta, dict)}, {}

    def _read_files(self, raw_index, previous_map):
        if any(path.is_symlink() for path in (self.directory, *self.directory.parents)):
            raise ValueError('memory directory cannot use symlinks')
        files_index, _ = self._normalized_index(raw_index)
        entries: dict[str, dict] = {}
        locations: dict[str, str] = {}
        disk_files: dict[str, dict] = {}
        legacy_paths: list[Path] = []
        if self.source_files is not None:
            for relative, payload in sorted(self.source_files.items()):
                path = Path(relative)
                if path.parent.as_posix() != '.fruitfly/memory' or path.suffix != '.md':
                    continue
                for entry in self.codec.decode_file(path.name, self.scope, payload.decode('utf-8'), known=previous_map):
                    entries[entry['id']] = entry
                    locations[entry['id']] = path.name
                disk_files[path.name] = {'hash': content_hash(payload.decode('utf-8')),
                                        'ids': [entry['id'] for entry in entries.values() if locations[entry['id']] == path.name]}
            return entries, locations, disk_files, legacy_paths
        if not self.directory.is_dir():
            return entries, locations, disk_files, legacy_paths
        for path in sorted(self.directory.glob('*.md')):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError('invalid memory file')
                payload = stream.read(64001)
            if len(payload) > 64000:
                raise ValueError('memory file exceeds size limit')
            text = payload.decode('utf-8')
            file_hash = content_hash(text)
            tracked = files_index.get(path.name, {})
            if path.name.startswith('generated-'):
                if tracked.get('retired') == file_hash:
                    continue
                entry = self.legacy_codec.decode(path.name, self.scope, text)
                if entry is None:
                    continue
                if tracked.get('retired'):
                    entry = {**entry, 'id': self.legacy_codec.identity(path.name, self.scope), 'supersedes': []}
                if entry['id'] in entries:
                    raise ValueError('duplicate Markdown memory identity: ' + entry['id'])
                entries[entry['id']] = entry
                locations[entry['id']] = path.name
                legacy_paths.append(path)
                continue
            decoded = self.codec.decode_file(path.name, self.scope, text, known=previous_map)
            for entry in decoded:
                if entry['id'] in entries:
                    raise ValueError('duplicate Markdown memory identity: ' + entry['id'])
                entries[entry['id']] = entry
                locations[entry['id']] = path.name
            disk_files[path.name] = {'hash': file_hash, 'ids': [entry['id'] for entry in decoded]}
        return entries, locations, disk_files, legacy_paths

    def _snapshot(self):
        state = super().read()
        raw_index = self._entries(state, self.index_key)
        files_index, retired_map = self._normalized_index(raw_index)
        raw_library = self._entries(state, self.library_key)
        previous_map = {row['id']: row for row in raw_library} if isinstance(raw_library, list) else {}
        disk_entries, locations, disk_files, legacy_paths = self._read_files(raw_index, previous_map)

        materialized_ids = {
            identity
            for meta in files_index.values()
            for identity in meta.get('ids', ())
        }
        merged = {}
        for identity, row in previous_map.items():
            if identity in disk_entries:
                continue
            if identity in materialized_ids:
                retired_map[identity] = content_hash(canonical_json(row))
                continue
            merged[identity] = row
        merged.update(disk_entries)
        for entry in merged.values():
            if isinstance(entry.get('supersedes'), list):
                entry['supersedes'] = [item for item in entry['supersedes'] if item in merged]

        if self.index_key in state['libraries'] or merged:
            state['libraries'][self.library_key] = self.artifacts.put_text(
                canonical_json([merged[key] for key in sorted(merged)])).artifact_id
        return state, {'files': files_index, 'retired': retired_map}, merged, locations, disk_files, legacy_paths

    def read(self):
        return self._snapshot()[0]

    def file_paths(self):
        _, _, _, locations, _, _ = self._snapshot()
        return {identity: str(self.directory / filename) for identity, filename in locations.items()}

    def materialize_checkpoint(self) -> None:
        state = super().read()
        has_legacy = self.directory.is_dir() and any(self.directory.glob('generated-*.md'))
        if (self.library_key in state['libraries'] and self.index_key not in state['libraries']) or has_legacy:
            self.mutate(lambda checkpoint: None)

    def mutate(self, change):
        if self.source_files is not None:
            raise ValueError("remote project content is read-only; publication requires a source writer")
        with self._lock():
            state, index, before, locations, disk_files, legacy_paths = self._snapshot()
            result = change(state)
            self._publish(state, index, before, locations, disk_files, legacy_paths)
            return result

    def write_checkpoint(self, state):
        _, index, before, locations, disk_files, legacy_paths = self._snapshot()
        self._publish(state, index, before, locations, disk_files, legacy_paths)

    def archive_stalled(self, conditions_id):
        """Retain unknown outcomes without replaying the original batch."""
        def archive(state):
            for row in state['pending'].values():
                if row['status'] == 'pending':
                    row['status'] = 'rejected'
            for row in state['operations'].values():
                if row['status'] in {'completed', 'discarded'}:
                    continue
                journal = self.read_journal(row) if 'journal' in row else None
                if (journal and row['status'] in {'running', 'cancelled'}
                        and journal['conditions_id'] == conditions_id
                        and not any(call['started'] and 'response' not in call for call in journal['calls'])):
                    continue
                row['status'] = 'discarded'
                row['end_reason'] = 'automatic-archive'
                if journal:
                    captured = journal['checkpoint']
                    if row['operation'] == 'extract':
                        state['processed'] = max(state['processed'], len(captured['evidence']))
                    else:
                        turns = sum(entry['completed'] for entry in captured['evidence'])
                        state['consolidated_turns'] = max(state['consolidated_turns'], turns)
        self.mutate(archive)

    def _publish(self, state, index, before, locations, disk_files, legacy_paths):
        if self.library_key not in state['libraries'] and not disk_files and not legacy_paths:
            return super().write_checkpoint(state)
        raw_after = self._entries(state, self.library_key)
        after = {row['id']: row for row in raw_after} if isinstance(raw_after, list) else {}
        files_index, retired_map = self._normalized_index(index)
        for identity, filename in locations.items():
            if filename not in self._layer_filenames and not filename.startswith('generated-') and identity in before:
                after[identity] = before[identity]
        state['libraries'][self.library_key] = self.artifacts.put_text(
            canonical_json([after[key] for key in sorted(after)])).artifact_id

        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        new_files_index = {
            name: meta for name, meta in disk_files.items()
            if name not in self._layer_filenames and not name.startswith('generated-')
        }
        for kind in self.codec.kinds:
            filename = self.codec.filename_for(kind)
            path = self.directory / filename
            if path.is_symlink():
                raise ValueError('memory file cannot use a symlink')
            layer_entries = sorted(
                (entry for entry in after.values()
                 if entry.get('kind') == kind and entry.get('status', 'active') == 'active'
                 and locations.get(entry['id'], filename) in (self._layer_filenames | {filename})
                 or (entry.get('kind') == kind and entry.get('status', 'active') == 'active'
                     and locations.get(entry['id'], '').startswith('generated-'))),
                key=lambda entry: entry['id'],
            )
            text = self.codec.encode_layer(kind, layer_entries)
            if not text:
                if path.exists():
                    path.unlink()
                continue
            if not path.exists() or path.read_text(encoding='utf-8') != text:
                with NamedTemporaryFile(dir=self.directory, delete=False) as stream:
                    temp_path = Path(stream.name)
                    try:
                        stream.write(text.encode('utf-8'))
                        stream.flush()
                        os.fsync(stream.fileno())
                    except Exception:
                        temp_path.unlink(missing_ok=True)
                        raise
                os.replace(temp_path, path)
            new_files_index[filename] = {
                'hash': content_hash(text),
                'ids': [entry['id'] for entry in layer_entries],
            }
        for legacy in legacy_paths:
            if legacy.exists() and not legacy.is_symlink():
                legacy.unlink()
        directory = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        state['libraries'][self.index_key] = self.artifacts.put_text(
            canonical_json({'files': new_files_index, 'retired': retired_map})
        ).artifact_id
        return super().write_checkpoint(state)
