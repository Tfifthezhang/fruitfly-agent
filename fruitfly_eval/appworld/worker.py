"""Discover installed AppWorld task data. Model-generated code only runs in Docker."""
from importlib.metadata import version
from pathlib import Path
import re

from ..backends.worker import main
from .environment import execute


def probe(payload):
    from appworld import load_task_ids
    from appworld.common.constants import DATA_VERSION
    root = Path(payload['settings']['root']) / 'data'
    ids = load_task_ids(payload['selection'])
    rows = []
    for task in ids:
        if not re.fullmatch(r'[A-Za-z0-9-]+_[0-9]+', task):
            raise ValueError('unexpected AppWorld task ID')
        folder = root / 'tasks' / task
        if not (folder / 'specs.json').is_file():
            raise ValueError('missing task specification')
        if payload['full'] and not all((folder / name).exists() for name in ('dbs', 'ground_truth')):
            raise ValueError('missing application world or evaluation')
        rows.append({'id': task, 'scenario': task.rsplit('_', 1)[0]})
    return {'version': version('appworld'), 'data_version': DATA_VERSION, 'tasks': rows}


if __name__ == '__main__':
    main(probe, execute)
