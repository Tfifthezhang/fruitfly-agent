"""Session-granted media references over injected host storage callbacks."""
import re
from collections.abc import AsyncIterable
from typing import BinaryIO, Protocol

from fruitfly_agent.core.data_model.media import MAX_IMAGE_BYTES


class ResourceStreams(Protocol):
    """Storage belongs to the host. Access is scoped to this session."""

    def size(self, resource_id: str) -> int: ...
    def open(self, resource_id: str) -> BinaryIO: ...
    async def retain(self, chunks: AsyncIterable[bytes], mime: str, origin: str, limit: int) -> str: ...



class MediaResourceView:
    def __init__(self, registry, reader, writer=None, streams: ResourceStreams | None = None):
        self.reader, self.writer = reader, writer
        self.streams = streams
        self.registry = registry
        self.prefix = registry.mount('media', self._read, check=self._check if streams else None)

    def _check(self, digest):
        if not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('invalid media digest')
        self.streams.size('sha256:' + digest)

    def identify(self, path):
        if self.streams is None or not path.startswith(self.prefix):
            return None
        self.registry.check(path)
        return 'sha256:' + path.removeprefix(self.prefix)

    def reference(self, identity):
        self.streams.size(identity)
        return self.prefix + identity.removeprefix('sha256:')

    def _read(self, digest):
        if not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('invalid media digest')
        if self.streams and self.streams.size('sha256:' + digest) > MAX_IMAGE_BYTES:
            raise ValueError("resource requires streaming access")
        return self.reader('sha256:' + digest)

    def register(self, data, mime):
        if self.writer is None:
            raise ValueError('host media writer is unavailable')
        identity = self.writer(data, mime, 'tool:web_fetch')
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', identity):
            raise ValueError('host returned an invalid media identity')
        return identity, self.prefix + identity.removeprefix('sha256:')
