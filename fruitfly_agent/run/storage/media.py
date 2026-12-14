"""Session-granted immutable media over the ordinary artifact store."""
from __future__ import annotations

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
