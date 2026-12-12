"""Resolve a runtime profile against owner declarations."""
from __future__ import annotations

from dataclasses import replace
import hashlib
from fruitfly_agent.runtime_spec import MechanismSelection
from .parameters import decode_parameters
from fruitfly_agent.runtime_spec.profiles import inspect_harness_sources, load_harness_config, DEFAULT_PROMPT_ID
from .surfaces import configuration_surfaces


def configure_profile(profile, catalog):
    """Validate and project documents without constructing clients or writing files."""
    from .defaults import resolve_defaults
    missing_extensions = set(profile.extensions) - {row['source'] for row in catalog.extension_identities}
    if missing_extensions:
        raise ValueError('configuration requires loaded extensions: ' + ', '.join(sorted(missing_extensions)))
    if profile.configured:
        return profile
    if not profile.component_documents:
        return _surface_defaults(profile, catalog)
    profile = resolve_defaults(profile, catalog)
    surfaces = configuration_surfaces(catalog)
    selections, deferred = [], []
    result = replace(profile, artifact_contents={}, artifact_bindings={}, component_settings={},
                     prompt=DEFAULT_PROMPT_ID, execution={})
    for document in profile.component_documents:
        if document.implementation in surfaces:
            deferred.append(document)
            continue
        definition = catalog.get(document.implementation)
        if not definition.configurable:
            raise ValueError('internal owner is not a selectable mechanism: ' + document.implementation)
        if document.id != document.implementation or document.role != definition.configuration_role:
            raise ValueError('component does not match its registered ID/role: ' + document.id)
        if set(document.parameters) & {r.parameter for r in definition.model_role_parameters.values()}:
            raise ValueError('bind component model aliases through system models.roles: ' + document.id)
        parameters = decode_parameters(definition,dict(document.parameters))
        authored_parameters = dict(parameters)
        if set(parameters) & {r.parameter for r in definition.model_role_parameters.values()}:
            raise ValueError('bind component model aliases through system models.roles: ' + document.id)
        if definition.validate_parameters:
            definition.validate_parameters(parameters)
        parameters = definition.descriptor.normalize_parameters(parameters)
        for role, requirement in definition.model_role_parameters.items():
            field = requirement.parameter
            if role in profile.model_roles:
                binding = profile.model_roles[role]
                alias = binding if isinstance(binding, str) else ''
                if field in authored_parameters and authored_parameters[field] != alias:
                    raise ValueError('conflicting model role binding: ' + role)
                # Preserve inheritance through edits and materialization; bind at assembly.
                parameters[field] = alias
        selections.append(MechanismSelection(document.implementation, document.enabled, parameters))
        if set(document.artifacts) - definition.artifact_slots:
            raise ValueError('component artifacts have no registered owner: ' + document.id)
        for key, text in document.artifacts.items():
            if not document.enabled and definition.prepare_targets is None:
                continue
            reference = 'sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest()
            result = replace(result, artifact_bindings={**result.artifact_bindings, key: reference},
                             artifact_contents={**result.artifact_contents, reference: text})
    result = replace(result, mechanisms=tuple(selections))
    for document in deferred:
        owner, surface = surfaces[document.implementation]
        if document.id != surface.id or document.role != surface.role or (not document.enabled and not surface.allow_disabled):
            raise ValueError('configuration surface must match its registered enabled ID/role: ' + document.id)
        parameters = surface.normalize(dict(document.parameters))
        if not document.enabled:
            result = replace(result, mechanisms=(*result.mechanisms, MechanismSelection(owner, False)))
            continue
        if document.artifacts:
            slot = surface.artifact_slot or (surface.key if surface.binding == 'artifact' else None)
            if slot is None or set(document.artifacts) != {slot}:
                raise ValueError('surface artifact slots differ from the registered binding: ' + document.id)
            raw = document.artifacts[slot]
            restored = surface.restore(parameters, raw) if surface.binding == 'settings' else surface.decode(raw)
            if surface.normalize(restored) != parameters:
                raise ValueError('component artifact differs from its configured value: ' + document.id)
            reference = 'sha256:' + hashlib.sha256(raw.encode()).hexdigest()
            result = replace(result, artifact_bindings={**result.artifact_bindings, slot: reference},
                             artifact_contents={**result.artifact_contents, reference: raw})
        if surface.binding == 'settings' and document.id in result.artifact_bindings:
            parameters = surface.normalize(surface.restore(parameters,
                result.artifact_contents[result.artifact_bindings[document.id]]))
        if surface.binding == 'configuration':
            result = replace(result, **{surface.key: parameters})
        elif surface.binding == 'settings':
            result = replace(result, component_settings={**result.component_settings, surface.key: parameters})
        else:
            text = surface.encode(parameters)
            if surface.binding == 'artifact' and surface.key in result.artifact_bindings:
                original = result.artifact_contents[result.artifact_bindings[surface.key]]
                if surface.normalize(surface.decode(original)) != parameters:
                    raise ValueError('conflicting configured artifact values: ' + document.id)
                text = original
            reference = 'sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest()
            contents = {**result.artifact_contents, reference: text}
            if surface.binding == 'prompt':
                builtin = surface.reference(parameters) if surface.reference is not None else None
                result = replace(result, prompt=builtin or reference, artifact_contents=contents)
            elif surface.binding == 'artifact':
                derived = (surface.default is not None and not document.artifacts
                    and surface.key not in result.artifact_bindings
                    and parameters == surface.normalize(surface.default()))
                if not derived:
                    result = replace(result, artifact_bindings={**result.artifact_bindings, surface.key: reference},
                                     artifact_contents=contents)
            else:
                raise ValueError('unsupported registered configuration binding')
        # A virtual surface may require a real owner; explicit documents never
        # silently enable missing environment/tool dependencies.
        if not surface.standalone and not any(s.mechanism_id == owner for s in result.mechanisms):
            raise ValueError('configuration surface requires its explicit owner: ' + document.id + ' → ' + owner)
    catalog.resolve(result.mechanisms)
    return _surface_defaults(replace(result, configured=True), catalog)


def _surface_defaults(profile, catalog):
    from .defaults import read_default
    active = {selection.mechanism_id for selection in profile.mechanisms if selection.enabled}
    settings = dict(profile.component_settings)
    for name, (owner, surface) in configuration_surfaces(catalog).items():
        if surface.binding == 'settings' and surface.key not in settings and (owner in active or surface.standalone):
            document, _ = read_default(catalog, name)
            settings[surface.key] = surface.normalize(dict(document.parameters))
    return replace(profile, component_settings=settings)


def load_system_config(path, *, catalog=None, inspect_sources=False):
    if catalog is None:
        from .builtins import builtin_catalog
        catalog = builtin_catalog()
    config = inspect_harness_sources(path) if inspect_sources else load_harness_config(path)
    if not inspect_sources:
        return replace(config, profiles={key: configure_profile(value, catalog) for key, value in config.profiles.items()})
    profiles = {}
    errors = dict(config.profile_errors)
    for key, profile in config.profiles.items():
        try:
            profiles[key] = configure_profile(profile, catalog)
        except (TypeError, ValueError, OSError) as exc:
            errors[key] = f"Profile {key!r}: {exc}"
    if not profiles and errors:
        raise ValueError(errors.get(config.default_profile, next(iter(errors.values()))))
    return replace(config, profiles=profiles, profile_errors=errors)
