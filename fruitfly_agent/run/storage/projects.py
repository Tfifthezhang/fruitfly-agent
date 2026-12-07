"""Read project identities and atomically publish editable display names."""
import hashlib
import fcntl
import json
import re
from pathlib import Path

from fruitfly_agent.run.configuration.persistence import FileTransaction, write_bytes


class ProjectStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def directory(self, identity: str) -> Path:
        if not re.fullmatch(r"(?:remote-)?[0-9a-f]{64}", identity):
            raise ValueError("Invalid project identity")
        path = self.root / identity
        if any(parent.is_symlink() for parent in (path, *path.parents)):
            raise ValueError("Project storage cannot traverse symlinks")
        return path

    def records(self):
        if not self.root.exists():
            return ()
        rows = []
        for path in sorted(self.root.iterdir()):
            if not path.is_dir():
                continue
            try:
                self.directory(path.name)
            except ValueError:
                continue
            record = {}
            problem = ""
            try:
                marker = path / "project.json"
                if marker.is_symlink():
                    raise ValueError("Project record is a symlink")
                if marker.exists():
                    record = json.loads(marker.read_text())
                    if not isinstance(record, dict):
                        raise ValueError("Project record must be a mapping")
                    if record.get("id") != path.name or not isinstance(record.get("directory"), str):
                        raise ValueError("Project record conflicts with its directory")
                display = path / "display.json"
                if display.is_symlink():
                    raise ValueError("Display record is a symlink")
                data = display.read_bytes() if display.exists() else b""
                name = json.loads(data)["name"] if data else ""
                self.validate_name(name)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                record, name, data, problem = {}, "", b"", str(exc)
            rows.append((path.name, record, name, hashlib.sha256(data).hexdigest(), problem))
        return tuple(rows)

    @staticmethod
    def validate_name(name):
        if not isinstance(name, str) or len(name) > 120 or any(ord(c) < 32 or ord(c) == 127 for c in name):
            raise ValueError("Use a name of at most 120 characters without control characters")

    def rename(self, identity, name, revision):
        self.validate_name(name)
        target = self.directory(identity) / "display.json"
        if not target.parent.is_dir() or target.is_symlink():
            raise ValueError("Project storage is unavailable")
        lock = target.with_suffix(".lock")
        if lock.is_symlink():
            raise ValueError("Project display lock cannot be a symlink")
        with lock.open("a+b") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            try:
                files = FileTransaction.capture((target,))
                if hashlib.sha256(files.originals[target] or b"").hexdigest() != revision:
                    raise ValueError("Project name changed; reload before retrying")
                with files.writing((target,)):
                    write_bytes(target, json.dumps({"name": name.strip()}, ensure_ascii=False).encode())
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)
