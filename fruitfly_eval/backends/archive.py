"""Discover native Session roots without exposing upstream scoring material."""
from .material import read


class ProcessArchive:
    def __init__(self, owner):
        self.owner = owner

    def directory(self, root):
        directory = root / 'artifacts' / self.owner
        if directory.parent.is_symlink() or directory.is_symlink():
            raise ValueError('linked backend directory')
        return directory

    def trials(self, root):
        folder = self.directory(root) / 'trials'
        if folder.is_symlink():
            raise ValueError('linked trial directory')
        for trial in sorted(folder.glob('*')):
            if trial.is_symlink() or not trial.name.isdecimal() or not trial.is_dir():
                raise ValueError('invalid backend trial')
            yield trial

    def status(self, row):
        return 'error' if row.get('status') == 'error' else 'completed'


def archive_for(root):
    from ..catalog import builtin_catalog
    path = root / 'request.json'
    if path.is_file() and not path.is_symlink():
        try:
            request = read(path)
        except (OSError, ValueError):
            if (root / 'artifacts/harbor').is_dir():
                return None
            raise
        benchmark = request.get('benchmark') if isinstance(request, dict) else None
        identifier = benchmark.get('id') if isinstance(benchmark, dict) else None
        for adapter in builtin_catalog().adapters():
            if identifier == adapter.descriptor.benchmark_id:
                return getattr(adapter, 'archive', None)
    return None
