"""Publish a new validated content tree without replacing authored files."""
import os
from pathlib import Path
import shutil
import tempfile


def publish_tree(root: Path, identity: str, files: dict[str, bytes]) -> Path:
    if not identity or Path(identity).name != identity or identity in {'.', '..'}:
        raise ValueError('invalid content directory identity')
    root = Path(root)
    if any(path.is_symlink() for path in (root, *root.parents)):
        raise ValueError('content publication cannot traverse symlinks')
    target = root / identity
    if target.exists():
        raise ValueError('content destination already exists: ' + str(target))
    root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.prepare-', dir=root))
    try:
        for relative, data in files.items():
            path = Path(relative)
            if path.is_absolute() or '..' in path.parts:
                raise ValueError('invalid content resource path')
            destination = temporary / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open('xb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        if target.exists():
            raise ValueError('content destination changed before publication')
        temporary.rename(target)
        return target
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
