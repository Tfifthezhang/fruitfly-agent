"""Session-granted media references over injected host storage callbacks."""
import re


class MediaResourceView:
    def __init__(self, registry, reader, writer=None):
        self.reader, self.writer = reader, writer
        self.prefix = registry.mount('media', self._read)

    def _read(self, digest):
        if not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('invalid media digest')
        return self.reader('sha256:' + digest)

    def register(self, data, mime):
        if self.writer is None:
            raise ValueError('host media writer is unavailable')
        identity = self.writer(data, mime, 'tool:web_fetch')
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', identity):
            raise ValueError('host returned an invalid media identity')
        return identity, self.prefix + identity.removeprefix('sha256:')
