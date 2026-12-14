"""Immutable, content-addressed artifacts used by resolved runtimes."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from contextlib import contextmanager
from collections.abc import AsyncIterable
import os
from pathlib import Path
import re
import tempfile


_ARTIFACT_ID = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True)
class DataArtifactRef:
    """Stable reference to content stored by :class:`DataArtifactStore`."""

    artifact_id: str
    media_type: str
    size_bytes: int

    def __post_init__(self) -> None:
        if not _ARTIFACT_ID.fullmatch(self.artifact_id):
            raise ValueError("artifact_id must be a sha256 content identifier")
        if not isinstance(self.media_type, str) or not self.media_type.strip():
            raise ValueError("media_type must be a non-empty string")
        if (
            isinstance(self.size_bytes, bool)
            or not isinstance(self.size_bytes, int)
            or self.size_bytes < 0
        ):
            raise ValueError("size_bytes must be a non-negative integer")

    def to_dict(self) -> dict[str, str | int]:
        return {
            "id": self.artifact_id,
            "media_type": self.media_type,
            "size_bytes": self.size_bytes,
        }


class DataArtifactStore:
    """Persist immutable content under its SHA-256 identity.

    The store never overwrites content. It is deliberately a Run capability so
    Lab algorithms receive only explicit read/write callbacks during assembly.
    """

    def __init__(self, root: str | Path, *, legacy_root: Path | None = None) -> None:
        self.root = Path(root).resolve()
        self.legacy_root = legacy_root.resolve() if legacy_root is not None else None

    def put_text(self, content: str) -> DataArtifactRef:
        if not isinstance(content, str):
            raise TypeError("artifact content must be text")
        return self.put_bytes(content.encode('utf-8'), media_type='text/plain; charset=utf-8')

    def put_bytes(self, encoded: bytes, *, media_type='application/octet-stream') -> DataArtifactRef:
        """Store an original input or evidence artifact without lossy text decoding."""
        if not isinstance(encoded, bytes):
            raise TypeError('artifact content must be bytes')
        with self._staging() as (stream, temporary):
            stream.write(encoded)
            return self._commit(stream, temporary, hashlib.sha256(encoded), media_type)

    @contextmanager
    def _staging(self):
        self.root.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=".artifact-", dir=self.root)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                yield stream, temporary
        finally:
            temporary.unlink(missing_ok=True)

    def _commit(self, stream, temporary, digest, media_type):
        ref = DataArtifactRef("sha256:" + digest.hexdigest(), media_type, stream.tell())
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(temporary, self._path(ref.artifact_id))
        except FileExistsError:
            self.verify(ref)
        return ref

    async def put_stream(self, chunks: AsyncIterable[bytes], *, media_type: str,
                         limit: int) -> DataArtifactRef:
        digest = hashlib.sha256()
        with self._staging() as (stream, temporary):
            async for chunk in chunks:
                if not isinstance(chunk, bytes):
                    raise TypeError("resource chunks must be bytes")
                if stream.tell() + len(chunk) > limit:
                    raise ValueError(f"resource exceeds the {limit} byte limit")
                digest.update(chunk)
                stream.write(chunk)
            return self._commit(stream, temporary, digest, media_type)

    def verify(self, ref: DataArtifactRef) -> None:
        with self.open_binary(ref.artifact_id) as stream:
            if "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() != ref.artifact_id:
                raise ValueError(f"data artifact failed its content hash check: {ref.artifact_id}")
            if os.fstat(stream.fileno()).st_size != ref.size_bytes:
                raise ValueError("media resource size differs from the recorded size")


    def read_text(self, artifact_id: str) -> str:
        encoded = self.read_bytes(artifact_id)
        try:
            return encoded.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f'data artifact is not valid UTF-8 text: {artifact_id}') from exc

    def open_binary(self, artifact_id: str):
        """Open an artifact for streaming. The consumer verifies its digest."""
        path = self._path(artifact_id)
        if self.legacy_root is not None and not path.exists() and not path.is_symlink():
            path = self.legacy_root / path.name
        if path.is_symlink():
            raise ValueError(f"data artifact must not be a symlink: {artifact_id}")
        try:
            return path.open("rb")
        except FileNotFoundError as exc:
            raise ValueError(f"data artifact is unavailable: {artifact_id}") from exc

    def read_bytes(self, artifact_id: str) -> bytes:
        with self.open_binary(artifact_id) as stream:
            encoded = stream.read()
        actual_id = "sha256:" + hashlib.sha256(encoded).hexdigest()
        if actual_id != artifact_id:
            raise ValueError(f"data artifact failed its content hash check: {artifact_id}")
        return encoded

    def list_text_ids(self, *, limit: int = 100) -> tuple[str, ...]:
        """List local, verified UTF-8 candidates without following arbitrary paths."""
        if not self.root.is_dir():
            return ()
        found: list[str] = []
        for path in sorted(self.root.iterdir()):
            artifact_id = "sha256:" + path.name
            if path.is_symlink() or not path.is_file() or not _ARTIFACT_ID.fullmatch(artifact_id):
                continue
            try:
                self.read_text(artifact_id)
            except ValueError:
                continue
            found.append(artifact_id)
            if len(found) >= limit:
                break
        return tuple(found)

    def _path(self, artifact_id: str) -> Path:
        if not isinstance(artifact_id, str) or not _ARTIFACT_ID.fullmatch(artifact_id):
            raise ValueError("artifact_id must be a sha256 content identifier")
        return self.root / artifact_id.removeprefix("sha256:")


__all__ = [
    "DataArtifactRef",
    "DataArtifactStore",
]
