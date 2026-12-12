"""Project effective component documents and freeze a runnable system."""
from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from fruitfly_agent.runtime_spec import HarnessConfig
from fruitfly_agent.runtime_spec.components import ComponentConfiguration
from .parameters import encode_parameters, decode_parameters
from fruitfly_agent.runtime_spec.model_roles import ModelRoleBinding
from .surfaces import configuration_surfaces
from .normalization import configure_profile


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
        if old is not None and unchanged and not freeze and old.reference.get('default') is True:
            reference = {'default': True, **({'enabled': False} if not selection.enabled else {})}
            fresh = replace(old, enabled=selection.enabled, reference=reference)
        elif old is not None and unchanged and not freeze and old.enabled == fresh.enabled:
            fresh = old
        documents[selection.mechanism_id] = fresh
    active = {item.mechanism_id for item in profile.mechanisms if item.enabled}
    for name, (owner, surface) in surfaces.items():
        if owner not in active and not surface.standalone:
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
        model_bytes = Path(model_source).read_bytes()
        if model_path.exists() and model_path.read_bytes() != model_bytes:
            raise ValueError('candidate model catalog conflicts with frozen source')
        if not model_path.exists():
            with model_path.open('xb') as stream:
                stream.write(model_bytes)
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
