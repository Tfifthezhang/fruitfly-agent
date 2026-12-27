"""Freeze one model/profile selection without container-specific paths or secrets."""
from pathlib import Path
import re
from fruitfly_agent.lab.catalog import (builtin_catalog, configuration_resources, load_system_config, materialize_system,
                                         prepare_content_inputs)
from fruitfly_agent.providers.registry import load_model_specs


def freeze_runtime(request, destination):
    workspace = Path(request.runtime.working_directory).resolve()
    source = workspace / (request.runtime.config_path or '.fruitfly/default-config.yaml')
    catalog = builtin_catalog()
    profile = load_system_config(source, catalog=catalog).select(request.runtime.profile)
    profile = prepare_content_inputs(profile, catalog, workspace, {})
    selections = catalog.resolve(profile.mechanisms)
    if any(item.definition.tool_provider is not None or (
            'execution-env' in item.definition.provides and item.definition.descriptor.effects.uses_network)
            for item in selections):
        raise ValueError('external interaction requires local assembly without additional tool services')
    paths = profile.model_sources(source)
    if len(paths) != 1:
        raise ValueError('use an API-only model catalog for isolated interaction')
    specs = load_model_specs(*paths)
    executor = profile.model_profile or (next(iter(specs)) if len(specs) == 1 else None)
    if executor not in specs:
        raise ValueError('select an executor for interaction')
    specs[executor].require(streaming=True, tools=True)
    required = {executor, *profile.resolved_model_roles(executor).values(),
                *catalog.required_model_profiles(profile.mechanisms)}
    if required - specs.keys() or any(specs[key].access for key in required):
        raise ValueError('interaction requires declared API models')
    names = {specs[key].provider.api_key_env for key in required}
    if not all(re.fullmatch('[A-Za-z_][A-Za-z0-9_]*', name) for name in names):
        raise ValueError('invalid credential variable')

    def read(reference):
        if not re.fullmatch('sha256:[a-f0-9]{64}', reference):
            raise ValueError('expected a content address')
        path = workspace / '.fruitfly/artifacts' / reference[7:]
        if path.is_symlink():
            raise ValueError('external artifact links are unsupported')
        return path.read_text()

    materialize_system(profile, destination / 'config.yaml', catalog=catalog, artifact_reader=read,
                       model_source=paths[0], resources=configuration_resources(profile, catalog, workspace))
    return sorted(names)
