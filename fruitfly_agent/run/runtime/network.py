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


def process_route(route: Route | None, environment) -> dict[str, str]:
    """Only explicitly routed local processes receive proxy overrides."""
    if route is None:
        return {}
    if route.username_env or route.password_env:
        raise ValueError('Authenticated proxies are unavailable for shell commands')
    values = route.process_environment(dict(environment))
    if route.mode == 'environment':
        from urllib.parse import urlsplit
        for name, value in values.items():
            if not value or name.lower() == 'no_proxy':
                continue
            try:
                parsed = urlsplit(value)
                valid = (parsed.scheme in {'http', 'https', 'socks5'} and parsed.hostname
                         and parsed.port and parsed.username is None and parsed.password is None
                         and not parsed.query and not parsed.fragment and parsed.path in ('', '/')
                         and not any(c.isspace() for c in value))
            except ValueError:
                valid = False
            if not valid:
                raise ValueError('Shell environment proxies require a credential-free URL with port')
    return values
