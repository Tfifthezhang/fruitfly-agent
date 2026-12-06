"""Read explicit outbound routing policy without changing process state."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Mapping
import os
import re
import ssl
from urllib.parse import quote, urlsplit, urlunsplit

from fruitfly_agent.core.configuration_resources import decode_yaml


@dataclass(frozen=True)
class Route:
    mode: str = 'direct'
    proxy_url: str | None = None

    username_env: str | None = None
    password_env: str | None = None

    def identity(self) -> dict[str, str]:
        identity = {'mode': self.mode}
        if self.proxy_url is not None:
            identity['proxy_sha256'] = sha256(self.proxy_url.encode()).hexdigest()
        if self.username_env is not None and self.password_env is not None:
            identity['credential_reference_sha256'] = sha256(
                (self.username_env + ':' + self.password_env).encode()).hexdigest()
        return identity

    def client_options(self, environment: Mapping[str, str] | None = None) -> dict:
        options: dict = {'trust_env': self.mode == 'environment'}
        if self.proxy_url:
            if self.username_env and self.password_env:
                source = environment if environment is not None else os.environ
                username, password = source.get(self.username_env), source.get(self.password_env)
                if not username or not password:
                    raise ValueError('Proxy credentials are missing from the secret environment')
                parts = urlsplit(self.proxy_url)
                authority = f"{quote(username, safe='')}:{quote(password, safe='')}@{parts.netloc}"
                options['proxy'] = urlunsplit(parts._replace(netloc=authority))
            else:
                options['proxy'] = self.proxy_url
        if not options['trust_env']:
            ca_file = os.environ.get('SSL_CERT_FILE')
            ca_dir = os.environ.get('SSL_CERT_DIR')
            if ca_file or ca_dir:
                options['verify'] = ssl.create_default_context(cafile=ca_file, capath=None if ca_file else ca_dir)
        return options

    def process_environment(self, environment: dict[str, str]) -> dict[str, str]:
        keys = ('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy')
        values = {key: '' for name in keys for key in (name, name.upper())}
        if self.mode == 'environment':
            values.update({key: environment[key] for key in values if key in environment})
        elif self.proxy_url:
            if self.username_env:
                raise ValueError('Authenticated proxies are unavailable for MCP processes')
            names = keys[:3] if not self.proxy_url.startswith('socks5:') else ('all_proxy',)
            for name in names:
                values[name] = values[name.upper()] = self.proxy_url
        return values


def load_routes(path: Path | None) -> tuple[Route, dict[str, Route]]:
    if path is None:
        return Route(), {}
    return parse_policy(path.read_bytes())[:2]


def parse_policy(content: bytes) -> tuple[Route, dict[str, Route], dict[str, Route]]:
    raw = decode_yaml(content)
    if not isinstance(raw, dict) or raw.keys() - {'default', 'proxies', 'routes'}:
        raise ValueError('Invalid network policy fields')
    proxies = raw.get('proxies', {})
    if not isinstance(proxies, dict):
        raise ValueError('proxies must be a mapping')
    reserved = {'direct', 'inherit', 'environment', 'proxy'}
    for name, value in proxies.items():
        if name in reserved or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name):
            raise ValueError('Proxy names must be distinct identifiers and cannot be mode names')
        if not isinstance(value, dict) or value.keys() - {'url', 'username_env', 'password_env'} or not isinstance(value.get('url'), str):
            raise ValueError('A proxy must declare one URL')
        if {'username_env', 'password_env'} & value.keys():
            for key in ('username_env', 'password_env'):
                name = value.get(key)
                if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
                    raise ValueError('Proxy authentication requires two secret variable names')
        try:
            url = urlsplit(value['url'])
            port = url.port
        except ValueError:
            raise ValueError('Invalid proxy host or port') from None
        if (url.scheme not in {'http', 'https', 'socks5'} or not url.hostname
                or not port or url.username is not None or url.password is not None
                or url.path not in {'', '/'} or url.query or url.fragment):
            raise ValueError('Proxy requires an HTTP(S) or SOCKS5 host and port without credentials')

    def parse(value: object, default: Route | None = None) -> Route:
        if not isinstance(value, dict):
            raise ValueError('Network route must be a mapping')
        mode = value.get('mode')
        if value.keys() == {'mode'}:
            if mode in ('direct', 'environment'):
                return Route(mode)
            if mode == 'inherit' and default is not None:
                return default
        if mode == 'proxy' and value.keys() == {'mode', 'proxy'}:
            name = value['proxy']
            if isinstance(name, str) and name in proxies:
                return Route('proxy', proxies[name]['url'], proxies[name].get('username_env'), proxies[name].get('password_env'))
        raise ValueError('Invalid network mode or proxy reference')

    default = parse(raw.get('default', {'mode': 'direct'}))
    routes = raw.get('routes', {})
    if not isinstance(routes, dict) or routes.keys() - {'connections', 'services'}:
        raise ValueError('Invalid network route groups')
    def group(name: str) -> dict[str, Route]:
        entries = routes.get(name, {})
        if not isinstance(entries, dict) or any(not isinstance(key, str) for key in entries):
            raise ValueError('Network routes must be a string-keyed mapping')
        return {key: parse(value, default) for key, value in entries.items()}

    return default, group('connections'), group('services')
