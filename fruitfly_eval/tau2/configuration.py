"""Owner configuration and content lock for the original text simulator."""
import re
from pathlib import Path
from fruitfly_eval.backends.material import absolute, digest, fields, fingerprint, positive

VERSION = '0.2.0'


def validate(value):
    fields(value, ('python', 'source', 'source_sha256', 'cache_root', 'smoke_task', 'simulation'))
    absolute(value['source'])
    if not re.fullmatch('[a-f0-9]{64}', str(value['source_sha256'])):
        raise ValueError('expected a source SHA-256')
    sim = fields(value['simulation'], ('user_model', 'max_steps', 'max_errors', 'seed', 'secret_env'))
    if not isinstance(sim['user_model'], str) or not sim['user_model'].strip():
        raise ValueError('simulator model required')
    if type(sim['seed']) is not int or not 0 <= sim['seed'] < 2**32:
        raise ValueError('invalid simulation seed')
    for key in ('max_steps', 'max_errors'):
        positive(sim[key])
    if not isinstance(sim['secret_env'], list) or any(
            not isinstance(name, str) or not re.fullmatch('[A-Z][A-Z0-9_]*_(API_KEY|TOKEN)', name)
            for name in sim['secret_env']):
        raise ValueError('simulator credentials require environment variable names')


def source_identity(root):
    return digest({name: fingerprint(root / name) for name in ('pyproject.toml', 'src/tau2', 'data/tau2')})


def material(settings):
    root = Path(settings['source'])
    identity = source_identity(root)
    if identity != settings['source_sha256']:
        raise ValueError('Tau2 source or data differ from pin')
    return {'source_sha256': identity}


def environment(settings):
    return {'TAU2_DATA_DIR': str(Path(settings['source']) / 'data'), 'LITELLM_LOCAL_MODEL_COST_MAP': 'True'}
