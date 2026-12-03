"""Read one explicitly selected portable Skill directory."""
from base64 import b64encode
from dataclasses import dataclass
import os
from pathlib import Path

from .methods.indexed_documents.parser import load_skill_document
from .packages import SkillPackage, package_entry
from .installation import prepare_installation


@dataclass(frozen=True)
class DirectorySkillSource:
    directory: Path
    source: str | None = None
    revision: str | None = None

    def load(self):
        root = self.directory.resolve()
        skill = load_skill_document(root / 'SKILL.md')
        references: dict[str, str] = {}
        bundled: dict[str, str] = {}
        total_bundled = 0
        for parent, folders, files in os.walk(root):
            folders[:] = sorted(f for f in folders if f not in {'.git', '.fruitfly', '__pycache__', 'node_modules'})
            for relative in (*folders, *files):
                candidate = Path(parent) / relative
                if candidate.is_symlink():
                    raise ValueError('Skill bundled resource cannot be a symlink')
            for filename in sorted(files):
                path = Path(parent) / filename
                rel = path.relative_to(root).as_posix()
                if rel == 'SKILL.md' or filename in {'.env', 'secrets.env'}:
                    continue
                if '%' in rel or '\\' in rel or any(ord(c) < 32 for c in rel):
                    raise ValueError('Skill source has an unsupported resource path')
                if not path.is_file():
                    raise ValueError('Skill bundled resource must be a regular file')
                with path.open('rb') as stream:
                    data = stream.read(10_485_761)
                if len(data) > 10_485_760:
                    raise ValueError(f'Skill bundled file exceeds 10 MiB limit: {rel}')
                if path.suffix in {'.md', '.txt'} and len(references) < 512 and len(data) <= 512_000:
                    try:
                        references[rel] = data.decode('utf-8')
                        continue
                    except UnicodeDecodeError:
                        pass
                total_bundled += len(data)
                if total_bundled > 104_857_600 or len(bundled) >= 16384:
                    raise ValueError('Skill bundled files exceed the portable package limits')
                bundled[rel] = b64encode(data).decode('ascii')
        source = self.source or str(root)
        entry = package_entry(skill, references, source, self.revision or 'local', 'Unspecified', bundled_files=bundled)
        return SkillPackage((entry,), source, self.revision or entry['origin']['digest'])


def admit_directory(existing, path, *, source=None, revision=None):
    return prepare_installation(existing, DirectorySkillSource(path, source, revision))
