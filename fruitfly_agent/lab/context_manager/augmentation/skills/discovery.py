"""Owner-defined bounded project Skill discovery with attributed identities."""
from hashlib import sha256
from pathlib import Path
from .directory_source import DirectorySkillSource
from .methods.indexed_documents.parser import load_skills

PROJECT_ROOTS = ('.fruitfly/skills', '.agents/skills', '.claude/skills', '.agent/skills', '.skills')


def discover(directory: Path, roots=PROJECT_ROOTS, *, scope='project'):
    entries, diagnostics, seen = [], [], set()
    directory = Path(directory).resolve()
    for relative in dict.fromkeys(roots):
        root = directory / relative
        if root.is_symlink() or not root.resolve().is_relative_to(directory):
            diagnostics.append('Skill source must stay inside its declared root: ' + relative)
            continue
        result = load_skills(root)
        diagnostics.extend(result.diagnostics)
        for skill in result.skills:
            path = Path(skill.file_path)
            if path in seen:
                continue
            seen.add(path)
            source = path.relative_to(directory).as_posix()
            try:
                package = DirectorySkillSource(path.parent).load()
                entry = dict(package.entries[0])
                source = path.relative_to(directory).as_posix()
                entry['id'] = 'skill-' + sha256((scope + ':' + source).encode()).hexdigest()[:24]
                entry['origin'] = {**entry['origin'], 'source': scope + ':' + source}
                entries.append(entry)
            except (ValueError, OSError, UnicodeError) as exc:
                diagnostics.append(source)
                diagnostics.append(str(exc))
    return entries, diagnostics
