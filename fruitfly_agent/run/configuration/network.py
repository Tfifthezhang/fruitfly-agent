"""Read and validate network drafts without creating clients."""
from pathlib import Path

from fruitfly_agent.core.configuration_resources import decode_yaml
from fruitfly_agent.network.policy import parse_policy


def network_path(config_path: Path, reference: str) -> Path:
    return (config_path.parent / Path(reference).expanduser()).resolve()


def network_document(config_path: Path, profile) -> dict:
    if profile.network_content is not None:
        return decode_yaml(profile.network_content)
    if profile.network_file is None:
        return {'default': {'mode': 'direct'}}
    return decode_yaml(network_path(config_path, profile.network_file).read_bytes())


def network_payload(config_path: Path, profile) -> dict[Path, str]:
    if profile.network_content is None:
        return {}
    parse_policy(profile.network_content)
    target = network_path(config_path, profile.network_file)
    if target.exists() and not any(source.path == str(target) for source in profile.source_files):
        raise ValueError('Network policy appeared after staging; reload configuration before saving')
    return {target: profile.network_content.decode('utf-8')}


def service_rows(models, connections, service_labels):
    """Project configured connections into a flat service list."""
    from fruitfly_agent.interactive.contracts.network import NetworkService
    from fruitfly_agent.providers.services import service_definition

    groups = {}
    for spec in models:
        if spec.access:
            key = spec.access['integration']
            group = 'Subscription'
            label = connections[key]
        else:
            key = 'api.' + spec.service
            group = 'API key'
            label = service_definition(spec.service, spec.provider.protocol).label or spec.service
        entry = groups.setdefault((group, key), (label, set()))
        if spec.connection_id:
            entry[1].add(spec.connection_id)
    for key, label in connections.items():
        groups.setdefault(('Subscription', key), (label, set()))
    rows = [NetworkService(label, group, 'connections', (key, *sorted(names - {key})))
            for (group, key), (label, names) in sorted(groups.items())]
    rows.extend(NetworkService(label, 'Services', 'services', (key,))
                for key, label in sorted(service_labels.items()))
    return tuple(rows)


def service_labels(catalog, profiles, workspace):
    """Use the same declared services for both route validation and display."""
    labels = {}
    for definition in catalog.definitions():
        if definition.network_services is None:
            continue
        for profile in profiles:
            values = next((item.parameters for item in profile.mechanisms
                           if item.mechanism_id == definition.descriptor.mechanism_id), {})
            for key in definition.network_services(definition.descriptor.normalize_parameters(values), workspace):
                label = definition.descriptor.label
                labels[key] = label + (' · ' + key.split('.', 1)[1] if '.' in key else '')
    return labels
