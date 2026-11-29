"""Bounded OptimizationTarget for improvement-scheduling."""
from __future__ import annotations

from copy import deepcopy
import json

from fruitfly_agent.improvement.contracts.optimization import (
    OptimizationField,
    OptimizationSpec,
    TargetBinding,
    TargetSnapshot,
)
from fruitfly_agent.improvement.contracts.versions import canonical_json
from .contracts import ScheduleState

_COMPONENT = 'improvement-scheduling'
_EXPLORATION = 'parameters.settings.exploration_bonus'
_MAX_PARALLEL = 'parameters.settings.max_parallel_groups'
_SCHEMA = 'scheduling-settings-v1'


class SchedulingTarget:
    structured_parameters = True
    component_kind = 'improvement-policy'
    label = 'Contrastive group optimization scheduling'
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
                or not isinstance(values.get('settings'), dict)
                or set(values['settings']) != set(self.parameters['settings'])):
            raise ValueError('candidate must preserve all scheduling settings')
        return normalize(values)

    def snapshot(self):
        return TargetSnapshot(_COMPONENT, canonical_json(self.parameters),
                              TargetBinding('artifact', _COMPONENT), _SCHEMA, 'I')

    def describe_fields(self, text=None):
        settings = (self.parameters if text is None else self.parse(text))['settings']
        if settings['method'] == 'sequential_stratum':
            default = SchedulingTarget({'settings': {'method': 'sequential_stratum'}}).parameters['settings']['exploration_bonus']
            return (OptimizationField(_EXPLORATION, 'number', 'Bandit exploration bonus across mechanism stages',
                                      settings['exploration_bonus'], default, minimum=0.0, maximum=10.0),)
        default = SchedulingTarget({'settings': {'method': 'parallel_tournament'}}).parameters['settings']['max_parallel_groups']
        return (OptimizationField(_MAX_PARALLEL, 'integer', 'Maximum distinct-stage groups competing in parallel',
                                  settings['max_parallel_groups'], default, minimum=2, maximum=4),)

    def validate_options(self, options):
        field = _EXPLORATION if self.parameters['settings']['method'] == 'sequential_stratum' else _MAX_PARALLEL
        if not isinstance(options, dict) or set(options) - {'editable_fields'} or options.get('editable_fields', [field]) != [field]:
            raise ValueError('scheduling grants select only the active method control field: ' + field)

    def validate(self, text):
        self.parse(text)

    def validate_change(self, text, options):
        self.validate_options(options)
        authored = self.parse(text)['settings']
        prior = self.parameters['settings']
        key = 'exploration_bonus' if prior['method'] == 'sequential_stratum' else 'max_parallel_groups'
        expected = deepcopy(self.parameters)
        expected['settings'][key] = authored[key]
        if self.parse(text) != expected:
            raise ValueError('candidate changed protected scheduling fields')

    def prepare_trial(self, config, text):
        raise ValueError('scheduling requires an isolated frozen-plan simulation')


def candidate_schedule(plan, state: ScheduleState, baseline, document, *, options):
    from ..components.text import TextComponentAdapter
    from . import select_generation_groups

    target = SchedulingTarget(baseline)
    adapter = TextComponentAdapter(target, target.component_kind)
    adapter.validate(document)
    text = adapter.to_text(document)
    target.validate_change(text, options)
    return select_generation_groups(plan, state, target.parse(text)['settings'])
