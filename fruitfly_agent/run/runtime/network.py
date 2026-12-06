"""Resolve a selected network policy for resource assembly."""
from hashlib import sha256
from pathlib import Path

from fruitfly_agent.network.policy import Route, parse_policy


def runtime_routes(config_path: Path, profile) -> tuple[Route, dict[str, Route], dict[str, Route]]:
    content = profile.network_content
    if content is None and profile.network_file is not None:
        path = (config_path.parent / Path(profile.network_file).expanduser()).resolve()
        content = path.read_bytes()
        receipt = next((source for source in profile.source_files if source.path == str(path)), None)
        if receipt is not None and sha256(content).hexdigest() != receipt.digest:
            raise ValueError('Network policy changed after configuration was loaded')
    if content is None:
        return Route(), {}, {}
    return parse_policy(content)


def select_model_route(spec, default: Route, connections: dict[str, Route]) -> Route:
    integration = spec.access['integration'] if spec.access else 'api.' + spec.service
    return connections.get(spec.connection_id or '', connections.get(integration, default))
