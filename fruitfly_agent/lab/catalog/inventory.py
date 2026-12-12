"""Inspect effective components and validate owner-granted edits."""
from __future__ import annotations

import hashlib
import json
from .parameters import encode_parameters, decode_parameters
from .surfaces import configuration_surfaces
from .materialization import component_profile


def edit_grants(profile, grants, catalog):
    """Normalize owner-declared field grants without encoding component IDs in hosts."""
    from fruitfly_agent.runtime_spec.documents import mapping
    surfaces = configuration_surfaces(catalog)
    options = {}
    if not isinstance(grants, dict) or not grants:
        raise ValueError('experiment edit must select at least one component')
    for name, grant in grants.items():
        mapping(grant, {'fields', 'bounds'}, 'component edit grant')
        fields, bounds = grant.get('fields'), grant.get('bounds', {})
        if (not isinstance(fields, list) or not fields or any(not isinstance(v, str) for v in fields)
                or len(set(fields)) != len(fields) or not isinstance(bounds, dict) or set(bounds) - set(fields)):
            raise ValueError('edit grant needs distinct fields and bounds for selected fields')
        normalize = surfaces[name][1].edit_options if name in surfaces else catalog.get(name).configuration_edit
        if normalize is None:
            raise ValueError('component has no registered field editing adapter: ' + name)
        value = normalize(fields, bounds)
        if value is not None:
            options[name] = value
    return options


def text_edit_options(fields, bounds):
    if len(fields)!=1 or fields[0] not in {'parameters.instructions.system','parameters.instructions.usage'} or bounds:
        raise ValueError('text component requires its instruction path without numeric bounds')
    return {}


def configuration_inventory(profile, catalog, *, artifact_reader=None):
    """Report configured/default values and declaration support without assembly."""
    surfaces = configuration_surfaces(catalog)
    profile = component_profile(profile, catalog, artifact_reader=artifact_reader)
    result = []
    for document in profile.component_documents:
        if document.implementation in surfaces:
            owner, surface = surfaces[document.implementation]
            effective = surface.normalize(dict(document.parameters))
            if surface.binding=='configuration':effective=surface.decode(surface.encode(effective))
            editable = surface.edit_options is not None
        else:
            definition = catalog.get(document.implementation)
            owner = definition.descriptor.mechanism_id
            effective = encode_parameters(definition,definition.descriptor.normalize_parameters(decode_parameters(definition,dict(document.parameters))))
            editable = definition.configuration_edit is not None
        def fields(value, prefix='parameters'):
            return {key: entry for name, item in value.items()
                for key, entry in (fields(item, prefix + '.' + name).items() if isinstance(item, dict)
                                   else [(prefix + '.' + name, item)])}
        authored = {} if document.reference.get('default') is True else fields(dict(document.parameters))
        origin = document.source or 'generated inline configuration'
        definition = catalog.get(owner)
        provenance = {key: {'effective': value, 'configured': key in authored,
            'origin': origin + ':' + key if key in authored else 'registered default: ' + owner}
            for key, value in fields(effective).items()}
        result.append({'id': document.id, 'role': document.role, 'implementation': document.implementation,
                       'owner': owner, 'enabled': document.enabled,
                       'configured': dict(document.parameters), 'effective': effective,
                       'source': origin, 'fields': provenance,
                       'source_kind': 'default' if document.reference.get('default') is True else 'explicit',
                       'content_sha256': 'sha256:' + hashlib.sha256(json.dumps(effective,
                           sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest(),
                       'implementation_id': definition.implementation_id,
                       'resource_capture': 'registered' if definition.configuration_snapshot else 'no local resource capture declared',
                       'field_editing_declared': editable, 'authorized': False,
                       'feature_path': [node.id for node in definition.feature_path],
                       'feature_labels': [node.label for node in definition.feature_path],
                       'artifacts': {key: 'sha256:' + hashlib.sha256(text.encode()).hexdigest()
                                     for key, text in document.artifacts.items()}})
    return result


def validate_component_options(catalog, name, options, inventory):
    surfaces = configuration_surfaces(catalog)
    if name in surfaces:
        surface = surfaces[name][1]
        if surface.edit_options is None:
            raise ValueError('component has no option validator: ' + name)
        if set(options) - {'editable_fields', 'bounds'}:
            raise ValueError('unsupported component options: ' + name)
        surface.edit_options(options.get('editable_fields', []), options.get('bounds', {}))
        if surface.validate_grants is not None:
            parameters = inventory.settings.get(surface.key)
            if parameters is None:
                from .defaults import read_default
                document, _ = read_default(catalog, name)
                parameters = dict(document.parameters)
            surface.validate_grants(surface.normalize(parameters), options)
        return
    owner = catalog.get(dict(inventory.owners)[name])
    if owner.component_validator is None:
        raise ValueError('component has no option validator: ' + name)
    owner.component_validator(name, options, inventory)
