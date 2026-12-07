"""Project storage projected into frontend entries."""
from pathlib import Path

from fruitfly_agent.interactive.contracts.projects import ProjectEntry


class ProjectService:
    def __init__(self, store):
        self.store = store

    def entries(self):
        rows = []
        for identity, record, name, revision, problem in self.store.records():
            kind = "remote" if identity.startswith("remote-") else "local"
            directory = record.get("directory", "")
            default = Path(directory).name if directory else "SSH project · " + identity[7:15]
            if kind == "local" and directory and not Path(directory).is_dir():
                problem = "Working directory is unavailable"
            rows.append(ProjectEntry(identity, name or default, directory, kind, revision, problem))
        return tuple(rows)

    def rename(self, identity, name, revision):
        self.store.rename(identity, name, revision)
