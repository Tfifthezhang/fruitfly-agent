"""Pure owner-declared configuration projection shared by all runtime consumers."""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import re
from typing import Callable

from fruitfly_agent.runtime_spec import HarnessConfig, MechanismSelection
from fruitfly_agent.runtime_spec.components import ComponentConfiguration
from .parameters import encode_parameters, decode_parameters
from fruitfly_agent.improvement.contracts.optimization import OptimizationSpec
from fruitfly_agent.runtime_spec.model_roles import ModelRoleBinding
from fruitfly_agent.runtime_spec.profiles import inspect_harness_sources, load_harness_config, DEFAULT_PROMPT_ID


@dataclass(frozen=True)
class PreparedContent:
    parameters: dict
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConfigurationSurface:
    id: str
    role: str
    binding: str
    key: str
    normalize: Callable
    encode: Callable = lambda parameters: parameters['text']
    decode: Callable = lambda text: {'text': text}
    edit_options: Callable | None = None
    restore: Callable = lambda parameters, text: json.loads(text)
    allow_disabled: bool = False
    default: Callable | None = None
    reference: Callable | None = None
    standalone: bool = False
    default_resource: tuple[str, str] | None = None
    optimization: OptimizationSpec | None = None
    target_factory: Callable | None = None
    kind: str = 'instructions'
    schema: str = 'text-v1'
    artifact_slot: str | None = None
    storage_scope: str = 'workspace'
    storage_directory: str | None = None
    validate_grants: Callable | None = None
    capture_personal: Callable | None = None
    prepare_inputs: Callable | None = None
    content_directory: str | None = None
    materialize_content: Callable | None = None

    def __post_init__(self):
        for callback in (self.capture_personal, self.prepare_inputs, self.materialize_content):
            if callback is not None and not callable(callback):
                raise TypeError('content preparation must be callable')
        if self.content_directory is not None and not re.fullmatch(r'[a-z][a-z0-9-]*', self.content_directory):
            raise ValueError('content directory must be an owned directory name')
        if self.storage_scope not in {'workspace', 'user'}:
            raise ValueError('unsupported retained storage scope')
        if self.storage_directory is not None and (
                self.storage_scope != 'workspace' or self.kind != 'retained-collection'
                or not re.fullmatch(r'[a-z][a-z0-9-]*', self.storage_directory)):
            raise ValueError('retained storage directory must be one workspace directory name')
        if self.default_resource is not None:
            from fruitfly_agent.runtime_spec.documents import validate_default_resource
            validate_default_resource(self.default_resource)
        if (not isinstance(self.id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', self.id)
                or self.role not in {'H', 'S', 'I'}
                or self.binding not in {'prompt', 'artifact', 'configuration', 'settings'}):
            raise ValueError('configuration surface needs a stable ID, H/S/I role and supported binding')
        if self.binding != 'prompt' and not self.key:
            raise ValueError('configuration binding requires an owned key')
        if any(not callable(value) for value in (self.normalize, self.encode, self.decode, self.restore)):
            raise TypeError('configuration surface operations must be callable')
        if self.validate_grants is not None and not callable(self.validate_grants):
            raise TypeError('configuration grant validator must be callable')
        if self.edit_options is not None and not callable(self.edit_options):
            raise TypeError('configuration edit normalizer must be callable')
        if self.default is not None and not callable(self.default):
            raise TypeError('configuration default must be callable')
        if self.reference is not None and not callable(self.reference):
            raise TypeError('configuration reference must be callable')
        if type(self.standalone) is not bool:
            raise TypeError('standalone must be boolean')
        if (self.optimization is None) != (self.target_factory is None):
            raise ValueError('editable surface must declare both optimization and target factory')
        if self.optimization is not None and self.optimization.role != self.role:
            raise ValueError('surface optimization role must match its owner')
        if self.artifact_slot is not None and self.artifact_slot != self.id:
            raise ValueError('surface artifact slot must match its registered identity')


def configuration_surfaces(catalog):
    surfaces = {}
    for definition in catalog.definitions():
        for surface in definition.configuration_surfaces:
            if surface.id in surfaces:
                raise ValueError('duplicate configuration surface: ' + surface.id)
            surfaces[surface.id] = (definition.descriptor.mechanism_id, surface)
    return surfaces


def configure_profile(profile, catalog):
    from .defaults import resolve_defaults
    missing_extensions = set(profile.extensions) - {row['source'] for row in catalog.extension_identities}
    if missing_extensions:
        raise ValueError('configuration requires loaded extensions: ' + ', '.join(sorted(missing_extensions)))
    """Validate and project documents without constructing clients or writing files."""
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


def component_profile(profile, catalog, *, artifact_reader=None, freeze=False):
    """Express current effective bindings as the same public component documents."""
    surfaces = configuration_surfaces(catalog)
    documents = {d.id: d for d in profile.component_documents}
    def read(reference):
        if reference in profile.artifact_contents:
            text = profile.artifact_contents[reference]
        else:
            if artifact_reader is None:
                raise ValueError('component artifact reader is required: ' + reference)
            text = artifact_reader(reference)
        if 'sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest() != reference:
            raise ValueError('component artifact content differs from reference: ' + reference)
        return text
    roles: dict[str, ModelRoleBinding] = {role: {'inherit': 'executor'} for definition in catalog.definitions()
        for role, requirement in definition.model_role_parameters.items()
        if requirement.fallback_role == 'executor'}
    roles.update(profile.model_roles)
    for selection in profile.mechanisms:
        definition = catalog.get(selection.mechanism_id)
        artifacts = {key: read(profile.artifact_bindings[key]) for key in definition.artifact_slots
                     if key in profile.artifact_bindings and (selection.enabled or definition.prepare_targets)}
        parameters = (definition.descriptor.normalize_parameters(selection.parameters)
                      if freeze else dict(selection.parameters))
        for role, requirement in definition.model_role_parameters.items():
            field = requirement.parameter
            alias = parameters.pop(field, None)
            if alias:
                roles[role] = alias
        fresh = ComponentConfiguration(selection.mechanism_id,
            definition.configuration_role, selection.mechanism_id, encode_parameters(definition,parameters), selection.enabled,
            artifacts=artifacts)
        old = documents.get(selection.mechanism_id)
        if old is None and definition.default_resource is not None and not artifacts:
            from .defaults import read_default
            default, _ = read_default(catalog, selection.mechanism_id)
            if definition.descriptor.normalize_parameters(decode_parameters(definition, dict(default.parameters))) == definition.descriptor.normalize_parameters(decode_parameters(definition, dict(fresh.parameters))):
                fresh = replace(fresh, reference={'default': True, **({'enabled': False} if not selection.enabled else {})})
        unchanged = (old is not None and old.artifacts == fresh.artifacts
            and definition.descriptor.normalize_parameters(decode_parameters(definition, dict(old.parameters)))
                == definition.descriptor.normalize_parameters(decode_parameters(definition, dict(fresh.parameters))))
        if unchanged and not freeze and old.reference.get('default') is True:
            reference = {'default': True, **({'enabled': False} if not selection.enabled else {})}
            fresh = replace(old, enabled=selection.enabled, reference=reference)
        elif unchanged and not freeze and old.enabled == fresh.enabled:
            fresh = old
        documents[selection.mechanism_id] = fresh
    active = {item.mechanism_id for item in profile.mechanisms if item.enabled}
    for name, (owner, surface) in surfaces.items():
        if owner not in active and not surface.standalone:
            if name not in documents:
                documents.pop(name, None)
            continue
        parameters = None
        if surface.binding == 'configuration':
            value = dict(getattr(profile, surface.key))
            if freeze and surface.key == 'execution':
                from fruitfly_agent.runtime_spec.execution import execution_values
                value = execution_values(value)
            parameters = surface.decode(json.dumps(value))
        elif surface.binding == 'settings':
            parameters = profile.component_settings.get(surface.key)
            if name in profile.artifact_bindings:
                parameters = surface.restore(parameters or {}, read(profile.artifact_bindings[name]))
            elif freeze and parameters is None and surface.default_resource is not None:
                from .defaults import read_default
                default, _ = read_default(catalog, name)
                parameters = dict(default.parameters)
        else:
            reference = profile.prompt if surface.binding == 'prompt' else profile.artifact_bindings.get(surface.key)
            if reference and reference.startswith('sha256:'):
                parameters = surface.decode(read(reference))
            elif reference and surface.binding == 'prompt':
                from fruitfly_agent.lab.base_prompt import get_builtin
                parameters = surface.decode(get_builtin(reference).text)
            elif surface.default is not None and (owner in active or surface.standalone):
                parameters = surface.default()
        if parameters is not None:
            old = documents.get(name)
            slot = surface.artifact_slot or (surface.key if surface.binding == 'artifact' else None)
            artifacts = ({slot: read(profile.artifact_bindings[slot])}
                if slot is not None and slot in profile.artifact_bindings
                else old.artifacts if old and slot else {})
            fresh = ComponentConfiguration(name, surface.role, name, parameters, artifacts=artifacts)
            # Keep authored references only when the values actually agree.
            if (old and surface.normalize(dict(old.parameters)) == surface.normalize(dict(parameters))
                    and old.artifacts == fresh.artifacts):
                fresh = old
            elif old is None and surface.default_resource is not None and not fresh.artifacts:
                # Only an absent authored value may acquire default intent.
                # Never infer inheritance for explicit text by equality.
                from .defaults import read_default
                default, _ = read_default(catalog, name)
                if surface.normalize(dict(default.parameters)) == surface.normalize(dict(parameters)):
                    fresh = replace(fresh, reference={'default': True})
            if freeze:
                fresh = replace(fresh, reference={}, source='')
            documents[name] = fresh
    roles.update({'executor': profile.model_profile} if profile.model_profile else {})
    return replace(profile, component_documents=tuple(documents.values()), model_roles=roles)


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


def configuration_resources(profile, catalog, workspace):
    """Capture only explicit owner-declared state; never discover unrelated files."""
    files = {}
    for item in catalog.resolve(profile.mechanisms):
        capture = item.definition.configuration_snapshot
        if capture is not None:
            for entry in capture(item.parameters, Path(workspace).resolve()).files:
                if entry.path in files and entry != files[entry.path]:
                    raise ValueError('configuration resources disagree: ' + entry.path)
                files[entry.path] = entry
    return tuple(files[key] for key in sorted(files))


def materialize_system(profile, destination, *, catalog=None, artifact_reader=None, model_source=None,
                       resources=(), model_companions=None):
    """Write an isolated complete system bundle; never change source documents."""
    if catalog is None:
        from .builtins import builtin_catalog
        catalog = builtin_catalog()
    import yaml
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Hosts own mutable configuration preconditions. Owner package receipts guard
    # default expansion here; adopted chat profiles may retain old file receipts.
    from fruitfly_agent.runtime_spec.documents import PackageDocumentSource
    for source in profile.source_files:
        if isinstance(source, PackageDocumentSource):
            source.check()
    projected = component_profile(profile, catalog, artifact_reader=artifact_reader, freeze=True)
    configure_profile(replace(projected, configured=False), catalog)
    if model_source is not None:
        model_path = destination.parent / 'models.yaml'
        data = Path(model_source).read_bytes()
        if model_path.exists() and model_path.read_bytes() != data:
            raise ValueError('candidate model catalog conflicts with frozen source')
        if not model_path.exists():
            with model_path.open('xb') as stream:
                stream.write(data)
        for name, body in (model_companions or {}).items():
            if Path(name).name != name or name in {'', '.', '..', 'models.yaml', destination.name, 'snapshot.json'}:
                raise ValueError('invalid frozen model resource name')
            target = destination.parent / name
            if target.exists():
                if target.read_bytes() != body:
                    raise ValueError('candidate model resource conflicts with frozen source')
            else:
                with target.open('xb') as stream:
                    stream.write(body)
        projected = replace(projected, model_catalog='models.yaml',
                            subscription_catalog=next(iter(model_companions or {}), None))
    data = HarnessConfig(profile.profile_id, {profile.profile_id: projected}).to_dict(references=False)
    network_resource = None
    if profile.network_file is not None:
        from fruitfly_agent.runtime_spec.documents import DocumentSource
        sources = [source for source in profile.source_files if isinstance(source, DocumentSource)]
        if not sources:
            raise ValueError('Referenced network policy has no captured configuration source')
        origin = (Path(sources[0].path).parent / Path(profile.network_file).expanduser()).resolve()
        receipt = next((source for source in sources if Path(source.path) == origin), None)
        if receipt is None:
            raise ValueError('Network policy is missing its configuration receipt')
        body = origin.read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        if digest != receipt.digest:
            raise ValueError('Network policy changed since configuration was loaded')
        from fruitfly_agent.network.policy import parse_policy
        parse_policy(body)
        with (destination.parent / 'network.yaml').open('xb') as stream:
            stream.write(body)
        data['network'] = {'file': 'network.yaml'}
        network_resource = {'path': 'network.yaml', 'sha256': digest}
    with destination.open('x', encoding='utf-8') as stream:
        yaml.safe_dump(data, stream, allow_unicode=True, sort_keys=False)
    snapshot = {'schema_version': 1, 'profile': profile.profile_id,
        'semantic_identity': projected.profile_hash,
        'sources': [{'path': source.path, 'sha256': source.digest} for source in profile.source_files],
        'implementations': {item.definition.descriptor.mechanism_id: item.definition.implementation_id
                            for item in catalog.resolve(projected.mechanisms)},
        'config_sha256': hashlib.sha256(destination.read_bytes()).hexdigest(),
        'components': [{'id': d.id, 'role': d.role, 'implementation': d.implementation,
                        'content_sha256': hashlib.sha256(json.dumps(d.to_dict(), sort_keys=True,
                            separators=(',', ':'), allow_nan=False).encode()).hexdigest()}
                       for d in projected.component_documents]}
    snapshot['resources'] = [network_resource] if network_resource else []
    for entry in resources:
        relative = Path(entry.path)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('configuration resource must be workspace-relative')
        target = destination.parent / 'resources' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('x', encoding='utf-8') as stream:
            stream.write(entry.content)
        snapshot['resources'].append({'path': 'resources/' + relative.as_posix(),
            'workspace_path': relative.as_posix(), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()})
    if resources:
        snapshot['working_directory'] = 'resources'
    if model_source is not None:
        if model_companions:
            snapshot['model_resources'] = {name: hashlib.sha256(body).hexdigest()
                                           for name, body in sorted(model_companions.items())}
        snapshot['model_catalog_sha256'] = hashlib.sha256((destination.parent / 'models.yaml').read_bytes()).hexdigest()
    with (destination.parent / 'snapshot.json').open('x', encoding='utf-8') as stream:
        json.dump(snapshot, stream, indent=2, ensure_ascii=False)
    return destination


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


def prepare_content_inputs(profile, catalog, workspace, personal_documents, source_files=None, diagnostics=None):
    """Capture owner content explicitly before synchronous runtime assembly."""
    from fruitfly_agent.improvement.contracts.components import ComponentBinding
    if source_files is not None:
        import tempfile
        with tempfile.TemporaryDirectory(prefix='fruitfly-content-') as directory:
            root = Path(directory)
            for name, data in source_files.items():
                path = Path(name)
                if path.is_absolute() or '..' in path.parts:
                    raise ValueError('captured project resource must be relative')
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            return prepare_content_inputs(profile, catalog, root, personal_documents, diagnostics=diagnostics)
    profile = configure_profile(profile, catalog)
    active = {item.definition.descriptor.mechanism_id: item.parameters
              for item in catalog.resolve(profile.mechanisms)}
    bindings = []
    for key, (owner, surface) in configuration_surfaces(catalog).items():
        if owner not in active or surface.prepare_inputs is None:
            continue
        values = surface.prepare_inputs(profile.component_settings[key], active[owner],
                                        workspace, personal_documents.get(key))
        if isinstance(values, PreparedContent):
            if diagnostics is not None:
                diagnostics.extend(values.diagnostics)
            values = values.parameters
        bindings.append(ComponentBinding(key, 'configuration', 'component.' + key,
                                         json.dumps(surface.normalize(values))))
    return bind_component_changes(profile, tuple(bindings), catalog=catalog) if bindings else profile


def personal_source_loaders(profile, catalog):
    """Bind enabled owner source policies for one exact prepared profile."""
    active = {item.definition.descriptor.mechanism_id: item.parameters
              for item in catalog.resolve(profile.mechanisms)}
    return {key: lambda root, existing, capture=surface.capture_personal, values=active[owner]: capture(root, values, existing)
            for key, (owner, surface) in configuration_surfaces(catalog).items()
            if surface.capture_personal is not None and owner in active}
