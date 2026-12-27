"""One installed SDK and immutable sandbox image per preparation."""
import re
from pathlib import Path
from fruitfly_eval.backends.material import absolute, fields, fingerprint, positive

VERSION = '0.1.3.post1'


def validate(value):
    fields(value, ('python', 'root', 'cache_root', 'smoke_task', 'sandbox'))
    absolute(value['root'])
    box = fields(value['sandbox'], ('image', 'cpu_count', 'memory_mb'))
    if not isinstance(box['image'], str) or not re.fullmatch(r'(?:[\w./:-]+@)?sha256:[0-9a-f]{64}', box['image']):
        raise ValueError('use a digest-pinned local image')
    positive(box['cpu_count'])
    positive(box['memory_mb'])


def material(settings):
    return {'data_sha256': fingerprint(Path(settings['root']) / 'data')}


def environment(settings):
    return {'APPWORLD_ROOT': settings['root']}
