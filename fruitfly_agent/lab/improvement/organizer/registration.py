"""Organizer configuration joins the existing Catalog surface declaration."""
from dataclasses import asdict
import json
from fruitfly_agent.lab.catalog.configuration import ConfigurationSurface
from fruitfly_agent.runtime_spec.documents import mapping, parameter_default
from .instructions import OrganizerInstructions, default_instructions, instruction_target


def normalize(parameters):
    mapping(parameters, {'instructions', 'settings'}, 'organizer parameters')
    value = mapping(parameters.get('instructions', {}), OrganizerInstructions.__dataclass_fields__, 'organizer instructions')
    settings = mapping(parameters.get('settings', {}), {'method', 'events_per_unit', 'extraction_model_requests', 'extraction_policy', 'max_events_per_member'}, 'organizer settings')
    method = settings.get('method', 'layered')
    if method not in {'layered', 'contrastive', 'direct'}:
        raise ValueError('organizer method must be layered, contrastive, or direct')
    resource = (__package__ + '.methods.' + method, 'defaults.yaml')
    resolved_instructions = {
        field: value.get(field, parameter_default(*resource, 'instructions.' + field))
        for field in OrganizerInstructions.__dataclass_fields__
    }
    if method == 'contrastive':
        forbidden = set(settings) & {'events_per_unit', 'extraction_model_requests', 'extraction_policy'}
        if forbidden:
            raise ValueError('contrastive organizer does not accept layered settings: ' + ', '.join(sorted(forbidden)))
        max_events = settings.get('max_events_per_member', parameter_default(*resource, 'settings.max_events_per_member'))
        if type(max_events) is not int or not (max_events == 0 or 4 <= max_events <= 256):
            raise ValueError('organizer max_events_per_member must be 0 (lossless) or between 4 and 256')
        return {'instructions': asdict(OrganizerInstructions(**resolved_instructions)),
                'settings': {'method': 'contrastive', 'max_events_per_member': max_events}}
    if method == 'direct':
        forbidden = set(settings) & {'events_per_unit', 'extraction_model_requests', 'extraction_policy', 'max_events_per_member'}
        if forbidden:
            raise ValueError('direct organizer does not accept extra settings: ' + ', '.join(sorted(forbidden)))
        return {'instructions': asdict(OrganizerInstructions(**resolved_instructions)),
                'settings': {'method': 'direct'}}
    if 'max_events_per_member' in settings:
        raise ValueError('max_events_per_member requires organizer method contrastive')
    limit = settings.get('events_per_unit', parameter_default(*resource, 'settings.events_per_unit'))
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError('organizer events_per_unit must be between 1 and 128')
    requests = settings.get('extraction_model_requests', parameter_default(*resource, 'settings.extraction_model_requests'))
    if type(requests) is not int or not 0 <= requests <= 4096:
        raise ValueError('organizer extraction_model_requests must be between 0 and 4096')
    policy = settings.get('extraction_policy', parameter_default(*resource, 'settings.extraction_policy'))
    if policy not in {'auto', 'all'}:
        raise ValueError('organizer extraction_policy must be auto or all')
    return {'instructions': asdict(OrganizerInstructions(**resolved_instructions)),
            'settings': {'method': 'layered', 'events_per_unit': limit, 'extraction_model_requests': requests, 'extraction_policy': policy}}


def edit_options(fields, bounds):
    options = {'editable_fields': list(fields), 'bounds': bounds}
    instruction_target().validate_options(options)
    return {'editable_fields': list(fields)}


def target(state, context, parameters):
    reference = context.artifact_bindings.get('improvement-organizer')
    text = context.artifact_reader(reference) if reference else None
    method = (parameters.get('settings') or {}).get('method', 'layered')
    defaults = default_instructions(method)
    owner = instruction_target(OrganizerInstructions(**parameters['instructions']), defaults=defaults)
    return instruction_target(owner.parse(text) if text else owner.instructions, text=text, defaults=defaults)


def restore(parameters, text):
    return {**parameters, **json.loads(text)}


def surface():
    return ConfigurationSurface('improvement-organizer', 'I', 'settings', 'organizer', normalize,
        edit_options=edit_options, restore=restore, standalone=True,
        default_resource=('fruitfly_agent.lab.improvement.organizer.methods.layered', 'defaults.yaml'),
        optimization=instruction_target().optimization, target_factory=target,
        kind='improvement-instructions', schema='role-instructions-v1', artifact_slot='improvement-organizer')
