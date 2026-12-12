"""Apply, normalize and reset component bindings."""
from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from .parameters import decode_parameters
from .surfaces import configuration_surfaces


def bind_component_changes(profile, bindings, *, catalog=None):
    """Apply registered publication values to a new profile without writing sources."""
    from fruitfly_agent.runtime_spec import apply_profile_binding
    result = profile
    for binding in bindings:
        reference = 'sha256:' + hashlib.sha256(binding.text.encode('utf-8')).hexdigest()
        contents = {**result.artifact_contents, reference: binding.text}
        if binding.kind == 'configuration':
            if catalog is not None:
                normalize_configuration_binding(binding.key, binding.text, catalog)
            result = apply_profile_binding(result, binding.kind, binding.key, binding.text)
        elif binding.kind == 'prompt':
            result = replace(result, prompt=reference)
        elif binding.kind == 'artifact':
            result = replace(result, artifact_bindings={**result.artifact_bindings, binding.key: reference})
        else:
            raise ValueError('unsupported component binding')
        result = replace(result, artifact_contents=contents)
    return result


def restore_component_settings(settings, artifact_key, text, catalog):
    """Update an existing settings surface through its registered artifact reader."""
    result = dict(settings)
    for _, surface in configuration_surfaces(catalog).values():
        if surface.binding == 'settings' and surface.id == artifact_key and surface.key in result:
            result[surface.key] = surface.normalize(surface.restore(result[surface.key], text))
    return result


def reset_artifact_binding(profile, key, catalog):
    """Restore one owner's defaults, removing its exact adopted text together."""
    from .defaults import read_default
    if key not in catalog.artifact_slots(profile.mechanisms):
        raise ValueError('artifact binding has no active owner: ' + key)
    settings = dict(profile.component_settings)
    replacements = {}
    for identity, (_, surface) in configuration_surfaces(catalog).items():
        if (surface.artifact_slot or (surface.key if surface.binding == 'artifact' else None)) != key:
            continue
        document, _ = read_default(catalog, identity)
        replacements[identity] = replace(document, reference={'default': True})
        if surface.binding == 'settings':
            settings[surface.key] = surface.normalize(dict(document.parameters))
    return replace(profile,
        artifact_bindings={name: value for name, value in profile.artifact_bindings.items() if name != key},
        component_settings=settings,
        component_documents=tuple(replacements.get(document.id, replace(document,
            artifacts={name: value for name, value in document.artifacts.items() if name != key}))
            for document in profile.component_documents))


def normalize_configuration_binding(key, text, catalog, *, grouped=False):
    """Normalize a configuration binding for the exact assembled execution identity."""
    if key == 'execution':
        from fruitfly_agent.runtime_spec import parse_execution
        values = parse_execution(text)
    elif key.startswith('component.'):
        from .parameters import decode_parameters
        name = key.removeprefix('component.')
        surfaces = configuration_surfaces(catalog)
        if name in surfaces:
            values = surfaces[name][1].normalize(json.loads(text))
        else:
            definition = catalog.get(name)
            # Publication bindings carry the owner's installer values. Component
            # files use grouped paths and are decoded by configure_profile.
            payload = json.loads(text)
            values = definition.descriptor.normalize_parameters(
                decode_parameters(definition, payload) if grouped else payload)
            if definition.validate_parameters:
                definition.validate_parameters(values)
    else:
        raise ValueError('unsupported configuration binding')
    return json.dumps(values, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
