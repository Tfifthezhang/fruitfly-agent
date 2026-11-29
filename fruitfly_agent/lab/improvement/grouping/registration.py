"""Register the streamlined 4-method group composition policy."""
from fruitfly_agent.lab.catalog.configuration import ConfigurationSurface
from fruitfly_agent.runtime_spec.documents import mapping, parameter_default

from .improvement import GroupingTarget, MAX_BATCH_SIZE
from .methods.fixed.algorithm import select as fixed
from .methods.random.algorithm import select as random

_RESOURCE = (__package__ + '.methods.fixed', 'defaults.yaml')
METHODS = {'fixed': fixed, 'random': random}
TEXT_METHODS = frozenset({'text'})
RESEARCH_METHODS = frozenset({'stage_contrastive'})
PARTITION_METHODS = RESEARCH_METHODS
STAGE_CONTRASTIVE_KEYS = (
    'sizing_mode', 'failures_per_group', 'max_failures', 'max_anchors',
    'min_marginal_gain', 'allow_anchor_reuse', 'similarity_weight', 'anchor_weight',
)


def normalize(parameters):
    mapping(parameters, {'settings', 'instructions'}, 'grouping parameters')
    keys = ('method', 'batch_size', 'seed')
    supplied = mapping(parameters.get('settings', {}), (*keys, *STAGE_CONTRASTIVE_KEYS,
                       'profile_mode', 'profile_max_requests', 'profile_max_characters'), 'grouping settings')
    method = supplied.get('method', parameter_default(*_RESOURCE, 'settings.method'))
    if not isinstance(method, str) or method not in {*METHODS, *TEXT_METHODS, *RESEARCH_METHODS}:
        raise ValueError('unknown improvement grouping method')
    if method == 'stage_contrastive':
        if 'batch_size' in supplied:
            raise ValueError('stage_contrastive uses failures_per_group, not batch_size')
        resource = (__package__ + '.methods.stage_contrastive', 'defaults.yaml')
        settings = {
            'method': 'stage_contrastive',
            'seed': supplied.get('seed', parameter_default(*resource, 'settings.seed')),
        }
        if type(settings['seed']) is not int:
            raise ValueError('grouping requires an integer seed')
        for key in (*STAGE_CONTRASTIVE_KEYS, 'profile_mode', 'profile_max_requests', 'profile_max_characters'):
            settings[key] = supplied.get(key, parameter_default(*resource, 'settings.' + key))
        if settings['sizing_mode'] not in {'fixed', 'adaptive'}:
            raise ValueError('sizing_mode must be fixed or adaptive')
        if type(settings['failures_per_group']) is not int or not 2 <= settings['failures_per_group'] <= 6:
            raise ValueError('failures_per_group must be an integer between 2 and 6')
        if type(settings['max_failures']) is not int or not settings['failures_per_group'] <= settings['max_failures'] <= 8:
            raise ValueError('max_failures must be an integer between failures_per_group and 8')
        if type(settings['max_anchors']) is not int or not 0 <= settings['max_anchors'] <= 4:
            raise ValueError('max_anchors must be an integer between 0 and 4')
        if type(settings['min_marginal_gain']) not in (int, float) or not 0 <= settings['min_marginal_gain'] <= 2:
            raise ValueError('min_marginal_gain must be between 0 and 2')
        if type(settings['allow_anchor_reuse']) is not bool:
            raise ValueError('allow_anchor_reuse must be a boolean')
        for key in ('similarity_weight', 'anchor_weight'):
            if type(settings[key]) is not int or not 0 <= settings[key] <= 16:
                raise ValueError(key + ' must be an integer between 0 and 16')
        if settings['profile_mode'] not in {'offline', 'supplied', 'model'}:
            raise ValueError('stage_contrastive profile_mode must be offline, supplied or model')
        for key in ('profile_max_requests', 'profile_max_characters'):
            if type(settings[key]) is not int or not 1 <= settings[key] <= 1_000_000:
                raise ValueError('invalid bounded profiling setting: ' + key)
        instructions = mapping(parameters.get('instructions', {}), {'profile'}, 'grouping instructions')
        prompt = instructions.get('profile', parameter_default(*resource, 'instructions.profile'))
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 16000:
            raise ValueError('grouping profile instruction must be bounded nonempty text')
        return {'settings': settings, 'instructions': {'profile': prompt}}

    if set(supplied) - set(keys):
        raise ValueError('profiling/stage settings require method stage_contrastive')
    if parameters.get('instructions'):
        raise ValueError('profile instructions require method stage_contrastive')
    settings = {key: supplied.get(key, parameter_default(*_RESOURCE, 'settings.' + key)) for key in keys}
    size, seed = settings['batch_size'], settings['seed']
    if type(size) is not int or not 1 <= size <= MAX_BATCH_SIZE or type(seed) is not int:
        raise ValueError('grouping requires a positive batch size and integer seed')
    return {'settings': settings}


def edit_options(fields, bounds):
    if bounds:
        raise ValueError('grouping size uses the registered bounds')
    options = {'editable_fields': list(fields)}
    if fields not in (['parameters.settings.batch_size'], ['parameters.settings.similarity_weight']):
        raise ValueError('grouping grants require one owner-declared policy field')
    return options


def target(state, context, parameters):
    return GroupingTarget(parameters)


def surface():
    return ConfigurationSurface('improvement-grouping', 'I', 'settings', 'grouping', normalize,
                                standalone=True, default_resource=_RESOURCE,
                                edit_options=edit_options, optimization=GroupingTarget.optimization,
                                target_factory=target, validate_grants=lambda parameters, options: GroupingTarget(parameters).validate_options(options),
                                kind=GroupingTarget.component_kind,
                                schema='group-settings-v1', artifact_slot='improvement-grouping')
