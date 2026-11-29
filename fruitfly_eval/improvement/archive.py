"""Resolve one permitted Eval root for Import and explicit supplement preparation."""
from pathlib import Path
from .evidence import safe_path


def archive_root(path):
    root = Path(path).resolve(strict=True)
    nested = root / 'run'
    if not (root / 'artifacts/harbor').is_dir() and (nested / 'artifacts/harbor').is_dir():
        if not safe_path(nested, root):
            raise ValueError('nested Eval evidence must not traverse symlinks')
        return nested
    return root
