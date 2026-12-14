"""Inspect one registered system without creating clients, Sessions or artifacts."""
import argparse
import json
from pathlib import Path

from fruitfly_agent.lab.catalog import builtin_catalog, load_system_config, configuration_inventory, component_profile
from fruitfly_agent.providers.registry import load_model_specs
from fruitfly_agent.lab.catalog import role_alias


def host_commands(names):
    """Locate caller-selected binaries without launching them or reading credentials."""
    import re
    import shutil
    if len(names) > 32 or any(not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.+-]{0,95}', n) for n in names):
        raise ValueError('provide up to 32 simple host executable names')
    return {name: bool(shutil.which(name)) for name in names}


def inspect_configuration(path, *, profile_id=None, catalog=None, commands=()):
    catalog = catalog or builtin_catalog()
    path = Path(path).resolve()
    profile = load_system_config(path, catalog=catalog).select(profile_id)
    models = load_model_specs(*profile.model_sources(path))
    executor = profile.model_profile
    if executor is None:
        if len(models) != 1:
            raise ValueError('select one executor model catalog profile')
        executor = next(iter(models))
    roles = catalog.resolve_model_roles(profile.mechanisms, profile.resolved_model_roles(executor))
    bindings = component_profile(profile, catalog).model_roles
    for alias in roles.values():
        if alias not in models:
            raise ValueError('unknown model catalog profile: ' + alias)
    diagnostics = []
    requirements = []
    for item in catalog.resolve(profile.mechanisms):
        owner = item.definition
        changed = [p.name for p in owner.descriptor.parameters
                   if owner.parameter_paths.get(p.name, '').startswith('instructions.')
                   and item.parameters.get(p.name, p.default) != p.default]
        diagnostics.append(dict(component=owner.descriptor.mechanism_id,
            changed_instructions=changed, credential_variables=list(owner.required_credentials(item.parameters)),
            tools=list(owner.descriptor.effects.tools)))
        for role, requirement in item.definition.model_role_parameters.items():
            requirements.append({'component': item.definition.descriptor.mechanism_id, 'role': role,
                'parameter': requirement.parameter, 'purpose': requirement.purpose,
                'active': requirement.required_when(item.parameters),
                'alias': role_alias(role, requirement, item.parameters, roles),
                'fallback_role': requirement.fallback_role, 'lazy': requirement.lazy})
    artifact_root = path.parent / 'artifacts' if path.parent.name == '.fruitfly' else path.parent / '.fruitfly/artifacts'
    from fruitfly_agent.network.policy import Route, parse_policy
    from .network import network_path
    if profile.network_file:
        default_route, connections, services = parse_policy(network_path(path, profile.network_file).read_bytes())
    else:
        default_route, connections, services = Route(), {}, {}
    return {'configuration': str(path),
            'network': {'file': profile.network_file, 'default': default_route.identity(),
                        'connections': {name: route.identity() for name, route in connections.items()},
                        'services': {name: route.identity() for name, route in services.items()}}, 'profile': profile.profile_id,
            'models': {role: {'alias': alias, 'binding': bindings.get(role, alias), 'model': models[alias].model,
                'sdk': models[alias].provider.sdk, 'protocol': models[alias].provider.protocol,
                'service': models[alias].service, 'connection': models[alias].connection_id,
                'parameters': dict(models[alias].parameters), 'transport': dict(models[alias].transport)}
                for role, alias in roles.items()},
            'model_requirements': requirements,
            'diagnostics': diagnostics,
            'host_commands': host_commands(commands),
            'model_credential_variables': sorted({models[a].provider.api_key_env for a in roles.values()
                                                   if models[a].provider.api_key_env}),
            'components': configuration_inventory(profile, catalog,
                artifact_reader=lambda reference: (artifact_root / reference[7:]).read_text(encoding='utf-8')),
            'sources': [{'path': source.path, 'sha256': source.digest} for source in profile.source_files],
            'model_connectivity': 'not checked'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('.fruitfly/config.yaml'))
    parser.add_argument('--profile')
    parser.add_argument('--check-command', action='append', default=[],
                        help='check one executable on the inspecting host PATH without running it')
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_configuration(args.config, profile_id=args.profile, commands=args.check_command), ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        parser.exit(2, 'error: ' + str(exc) + '\n')


if __name__ == '__main__':
    main()
