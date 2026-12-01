"""Grant bounded group-size or contrastive-weight changes over frozen pools."""
from copy import deepcopy
import json

from fruitfly_agent.improvement.contracts.optimization import (
    OptimizationField, OptimizationSpec, TargetBinding, TargetSnapshot,
)
from fruitfly_agent.improvement.contracts.versions import canonical_json

_COMPONENT = 'improvement-grouping'
_FIELD = 'parameters.settings.batch_size'
_SIMILARITY = 'parameters.settings.similarity_weight'
_SCHEMA = 'group-settings-v1'
MAX_BATCH_SIZE = 100_000


class GroupingTarget:
    structured_parameters = True
    component_kind = 'improvement-policy'
    label = 'Feedback group composition'
    required_capabilities = frozenset({'improver-comparison'})
    optimization = OptimizationSpec('I', 'parameters', required_capabilities=required_capabilities,
                                    default_selected=False)

    def __init__(self, parameters=None):
        from .registration import normalize
        self.parameters = normalize(parameters or {})

    def parse(self, text):
        from .registration import normalize
        values = json.loads(text)
        if (not isinstance(values, dict) or set(values) != set(self.parameters)
                or not isinstance(values['settings'], dict)
                or set(values['settings']) != set(self.parameters['settings'])):
            raise ValueError('candidate must preserve all grouping settings')
        return normalize(values)

    def snapshot(self):
        return TargetSnapshot(_COMPONENT, canonical_json(self.parameters),
                              TargetBinding('artifact', _COMPONENT), _SCHEMA, 'I')

    def describe_fields(self, text=None):
        settings = self.parameters if text is None else self.parse(text)
        method = settings['settings']['method']
        if method in {'causal_contrastive', 'coding_causal_contrastive'}:
            return (OptimizationField(
                _SIMILARITY, 'integer', 'Cross-domain background similarity penalty weight',
                settings['settings']['similarity_weight'],
                GroupingTarget({'settings': {'method': method}}).parameters['settings']['similarity_weight'],
                minimum=0, maximum=16,
            ),)
        return (OptimizationField(
            _FIELD, 'integer', 'Maximum number of tasks per group',
            settings['settings']['batch_size'], GroupingTarget({'settings': {'method': 'fixed'}}).parameters['settings']['batch_size'],
            minimum=1, maximum=MAX_BATCH_SIZE,
        ),)

    def validate_options(self, options):
        is_contrastive = self.parameters['settings']['method'] in {'causal_contrastive', 'coding_causal_contrastive'}
        field = _SIMILARITY if is_contrastive else _FIELD
        if (not isinstance(options, dict) or set(options) - {'editable_fields'}
                or options.get('editable_fields', [field]) != [field]):
            if is_contrastive:
                raise ValueError(f"{self.parameters['settings']['method']} grants only similarity_weight")
            raise ValueError('grouping grants select the bounded batch size')

    def validate(self, text):
        self.parse(text)

    def validate_change(self, text, options):
        self.validate_options(options)
        authored = self.parse(text)
        prior = self.parameters['settings']
        editable = 'similarity_weight' if prior['method'] in {'causal_contrastive', 'coding_causal_contrastive'} else 'batch_size'
        expected = deepcopy(self.parameters)
        expected['settings'][editable] = authored['settings'][editable]
        if authored != expected:
            raise ValueError('candidate changed protected grouping fields')

    def prepare_trial(self, config, text):
        raise ValueError('grouping requires an independent frozen-pool comparison')


def candidate_group(pool, source, baseline, document, *, options, position, members=None, features=None,
                    read_bytes=None, stage_profiles=None):
    from ..components.text import TextComponentAdapter
    from .publication import compose

    target = GroupingTarget(baseline)
    adapter = TextComponentAdapter(target, target.component_kind)
    adapter.validate(document)
    text = adapter.to_text(document)
    target.validate_change(text, options)
    return compose(pool, source, target.parse(text)['settings'], position, members, features=features,
                   read_bytes=read_bytes, stage_profiles=stage_profiles)
