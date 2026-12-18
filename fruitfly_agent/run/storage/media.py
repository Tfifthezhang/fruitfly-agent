"""Session-granted immutable media over the ordinary artifact store."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from tempfile import TemporaryFile

from fruitfly_agent.core.data_model import MediaBlock, ResourceMediaSource
from fruitfly_agent.core.extensions.protocols import SessionLike
from .artifacts import DataArtifactStore, DataArtifactRef


class SessionMedia:
    def __init__(self, store: DataArtifactStore, session: SessionLike) -> None:
        self.store, self.session = store, session
        self.grants: dict[str, DataArtifactRef] = {}
        for entry in session.read_all():
            if entry.type == 'meta' and entry.payload.get('kind') == 'mediaResource':
                record = entry.payload
                if not {'resource_id', 'media_type', 'size_bytes', 'origin'} <= record.keys():
                    raise ValueError('media resource record is incomplete')
                if not isinstance(record['origin'], str) or not record['origin']:
                    raise ValueError('media resource origin must be nonempty text')
                ref = DataArtifactRef(record['resource_id'], record['media_type'], record['size_bytes'])
                store.verify(ref)
                self.grants[ref.artifact_id] = ref

    def _grant(self, ref: DataArtifactRef, origin: str) -> str:
        if ref.artifact_id not in self.grants:
            self.session.append('meta', {'kind': 'mediaResource', 'resource_id': ref.artifact_id,
                'media_type': ref.media_type, 'size_bytes': ref.size_bytes, 'origin': origin})
            self.grants[ref.artifact_id] = ref
        return ref.artifact_id

    def put(self, data: bytes, media_type: str, origin: str) -> str:
        return self._grant(self.store.put_bytes(data, media_type=media_type), origin)

    async def retain(self, chunks, mime: str, origin: str, limit: int) -> str:
        ref = await self.store.put_stream(chunks, media_type=mime, limit=limit)
        identity = self._grant(ref, origin)
        self.session.append('meta', {'kind': 'resourceSource', 'resource_id': identity, 'origin': origin})
        return identity

    def size(self, resource_id: str) -> int:
        if resource_id not in self.grants:
            raise ValueError('media resource is not granted to this session')
        return self.grants[resource_id].size_bytes

    def open(self, resource_id: str):
        self.size(resource_id)
        return self.store.open_binary(resource_id)

    def read(self, resource_id: str) -> bytes:
        self.size(resource_id)
        return self.store.read_bytes(resource_id)

    @contextmanager
    def stage(self, block: MediaBlock, raw: bytes, origin: str):
        """Freeze authorized bytes until acceptance. Closing discards uncommitted data."""
        if not isinstance(block.source, ResourceMediaSource) or block.metadata is None:
            raise ValueError("staging requires a resource reference")
        if not isinstance(origin, str) or not origin.strip():
            raise ValueError("missing media origin")
        if (len(raw) != block.metadata.size_bytes
                or "sha256:" + hashlib.sha256(raw).hexdigest() != block.source.resource_id):
            raise ValueError("staged media differs from reference")
        size, identity = block.metadata.size_bytes, block.source.resource_id
        with TemporaryFile() as stream:
            stream.write(raw)
            del raw

            def commit():
                stream.seek(0)
                data = stream.read(size + 1)
                if "sha256:" + hashlib.sha256(data).hexdigest() != identity:
                    raise ValueError("staged media integrity failure")
                return self.put(data, block.media_type, origin)

            yield commit

    def resolve(self, block: MediaBlock, *, limit: int) -> bytes:
        """Resolve only a granted reference with matching size, type and digest."""
        if not isinstance(block.source, ResourceMediaSource) or block.metadata is None:
            raise ValueError("expected a media reference")
        identity = block.source.resource_id
        size = self.size(identity)
        if size != block.metadata.size_bytes or self.grants[identity].media_type != block.media_type:
            raise ValueError("media reference differs from grant")
        if type(limit) is not int or size > limit:
            raise ValueError("media exceeds resolution limit")
        with self.open(identity) as stream:
            data = stream.read(size + 1)
        if len(data) != size or "sha256:" + hashlib.sha256(data).hexdigest() != identity:
            raise ValueError("media integrity failure")
        return data

    def accept_from(self, parent: SessionMedia, resource_id: str) -> str:
        """Accept one host-selected artifact from a granted parent Session."""
        parent.size(resource_id)
        if parent.session is self.session or parent.store is not self.store:
            raise ValueError("delegation requires a separate Session on the shared artifact store")
        ref = parent.grants[resource_id]
        self.store.verify(ref)
        return self._grant(ref, "delegated-media")
