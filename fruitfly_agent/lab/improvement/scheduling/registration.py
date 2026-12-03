"""Register the mutually exclusive group scheduling I component."""
from typing import Any
from fruitfly_agent.lab.catalog.configuration import ConfigurationSurface
from fruitfly_agent.runtime_spec.documents import mapping, parameter_default

from .improvement import SchedulingTarget

SCHEDULING_METHODS = frozenset({'sequential_stratum', 'parallel_tournament'})
_SEQUENTIAL_KEYS = ('cooldown_decay', 'exploration_bonus', 'min_net_gain')
_TOURNAMENT_KEYS = ('max_parallel_groups', 'cooldown_decay', 'min_net_gain')
_DEFAULT_RESOURCE = (__package__ + '.methods.sequential_stratum', 'defaults.yaml')


def normalize(parameters):
    mapping(parameters, {'settings'}, 'scheduling parameters')
    supplied = mapping(parameters.get('settings', {}), ('method', *_SEQUENTIAL_KEYS, *_TOURNAMENT_KEYS), 'scheduling settings')
    method = supplied.get('method', 'sequential_stratum')
    if not isinstance(method, str) or method not in SCHEDULING_METHODS:
        raise ValueError('unknown improvement scheduling method')
    resource = (__package__ + '.methods.' + method, 'defaults.yaml')
    if method == 'sequential_stratum':
        if 'max_parallel_groups' in supplied:
            raise ValueError('sequential_stratum does not accept max_parallel_groups')
        settings: dict[str, Any] = {
            'method': 'sequential_stratum',
            'cooldown_decay': float(supplied.get('cooldown_decay', parameter_default(*resource, 'settings.cooldown_decay'))),
            'exploration_bonus': float(supplied.get('exploration_bonus', parameter_default(*resource, 'settings.exploration_bonus'))),
            'min_net_gain': float(supplied.get('min_net_gain', parameter_default(*resource, 'settings.min_net_gain'))),
        }
        if not 0.0 < settings['cooldown_decay'] <= 1.0:
            raise ValueError('cooldown_decay must be in (0, 1]')
        if not 0.0 <= settings['exploration_bonus'] <= 10.0:
            raise ValueError('exploration_bonus must be between 0 and 10')
        if not -1.0 <= settings['min_net_gain'] <= 100.0:
            raise ValueError('min_net_gain is out of range')
        return {'settings': settings}

    if 'exploration_bonus' in supplied:
        raise ValueError('parallel_tournament does not accept exploration_bonus')
    max_k = supplied.get('max_parallel_groups', parameter_default(*resource, 'settings.max_parallel_groups'))
    if type(max_k) is not int or not 2 <= max_k <= 4:
        raise ValueError('max_parallel_groups must be an integer between 2 and 4')
    settings = {
        'method': 'parallel_tournament',
        'max_parallel_groups': max_k,
        'cooldown_decay': float(supplied.get('cooldown_decay', parameter_default(*resource, 'settings.cooldown_decay'))),
        'min_net_gain': float(supplied.get('min_net_gain', parameter_default(*resource, 'settings.min_net_gain'))),
    }
    if not 0.0 < settings['cooldown_decay'] <= 1.0:
        raise ValueError('cooldown_decay must be in (0, 1]')
    if not -1.0 <= settings['min_net_gain'] <= 100.0:
        raise ValueError('min_net_gain is out of range')
    return {'settings': settings}


def edit_options(fields, bounds):
    if bounds:
        raise ValueError('scheduling uses registered bounds')
    if fields not in (['parameters.settings.exploration_bonus'], ['parameters.settings.max_parallel_groups']):
        raise ValueError('scheduling grants require one active method control field')
    return {'editable_fields': list(fields)}


def target(state, context, parameters):
    return SchedulingTarget(parameters)


def surface():
    return ConfigurationSurface(
        'improvement-scheduling', 'I', 'settings', 'scheduling', normalize,
        standalone=True, default_resource=_DEFAULT_RESOURCE,
        edit_options=edit_options, optimization=SchedulingTarget.optimization,
        target_factory=target,
        validate_grants=lambda parameters, options: SchedulingTarget(parameters).validate_options(options),
        kind=SchedulingTarget.component_kind,
        schema='scheduling-settings-v1', artifact_slot='improvement-scheduling',
    )
