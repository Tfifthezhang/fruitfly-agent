"""Catalog definitions; credential lookup stays with the injecting host."""
from dataclasses import replace
from fruitfly_agent.runtime_spec.documents import parameter_default
import re
from functools import partial

from fruitfly_agent.core.mechanisms import MechanismContribution, MechanismDescriptor, MechanismEffects, ParameterDescriptor
from fruitfly_agent.lab.catalog.models import MechanismDefinition, MechanismSetup, SetupCredential
from fruitfly_agent.improvement.contracts.versions import EXPERIMENT_BLOCKERS_COMPONENT
from .client import WebClient, WebConfig
from fruitfly_agent.lab.tools.methods.web_fetch.configuration import MediaSettings
from fruitfly_agent.lab.tools.improvement import native_tool
from fruitfly_agent.lab.catalog.classification import TOOLS, WEB
from .registry import WebServiceRegistry, default_service_registry
from fruitfly_agent.lab.tools.methods.web_fetch.algorithm import create_web_fetch_tool
from fruitfly_agent.lab.tools.methods.web_search.algorithm import create_web_search_tool


def definitions(registry: WebServiceRegistry | None = None):
    registry = registry or default_service_registry()
    defaults = WebConfig()
    common = (
        ParameterDescriptor("timeout_seconds", "number", "Request deadline", "Total seconds including queue, DNS, retries and redirects.", defaults.timeout_seconds, minimum=.01, maximum=120),
        ParameterDescriptor("max_retries", "integer", "Retries", "Additional attempts after transient HTTP/network failures.", defaults.max_retries, minimum=0, maximum=2),
        ParameterDescriptor("max_response_bytes", "integer", "Response bytes", "Maximum decoded response bytes.", defaults.max_response_bytes, minimum=1, maximum=10_000_000),
        ParameterDescriptor("cache_ttl_seconds", "number", "Cache lifetime", "Seconds before a successful response expires; zero disables caching.", defaults.cache_ttl_seconds, minimum=0, maximum=3600),
        ParameterDescriptor("cache_entries", "integer", "Cache entries", "Maximum runtime-local responses; zero disables caching.", defaults.cache_entries, minimum=0, maximum=128),
        ParameterDescriptor("max_redirects", "integer", "Redirect limit", "Maximum redirects for public page fetching; search redirects are always disabled.", defaults.max_redirects, minimum=0, maximum=10),
    )
    result = []
    for kind, label, description, order in (
        ("search", "Search the web", "Search public source URLs and bounded snippets through a configured service.", 25),
        ("fetch", "Fetch web content", "Read source text, discover media, validate images or retain original resources.", 26),
    ):
        params: tuple[ParameterDescriptor, ...] = common
        params += (
            ParameterDescriptor("backend", "choice", "Search service" if kind == "search" else "Fetch service",
                "Web service; API requests may incur charges.",
                parameter_default('fruitfly_agent.lab.tools.methods.web_' + kind, 'defaults.yaml', 'settings.backend'),
                choices=registry.choices(kind)),
            ParameterDescriptor("api_key_env", "string", "API key variable", "Secret variable name; blank uses the selected service default. Credential-free services ignore it.", parameter_default('fruitfly_agent.lab.tools.methods.web_' + kind, 'defaults.yaml', 'settings.api_key_env')),
        )
        if kind == 'fetch' and registry.choices('media'):
            media_defaults = MediaSettings()
            for name, field_type, low, high in (
                ('media_backend', 'choice', None, None),
                ('media_max_response_bytes', 'integer', 1, 10_000_000),
                ('resource_max_bytes', 'integer', 1, 2**31),
                ('media_cache_entries', 'integer', 0, 16),
                ('max_media_items', 'integer', 1, 100)):
                params += (ParameterDescriptor(name, field_type, name.replace('_', ' ').capitalize(),
                    'Media acquisition control; direct media accesses source servers independently of text service.',
                    getattr(media_defaults, name), minimum=low, maximum=high,
                    choices=registry.choices('media') if name == 'media_backend' else ()),)
        result.append(MechanismDefinition(
            MechanismDescriptor("web-" + kind + "-tool", label, description,
                contributions=(MechanismContribution("capability", "tools"),), parameters=params,
                install_order=order, effects=MechanismEffects(uses_network=True, tools=("web_" + kind,),
                    cost_notice="Queries are sent to the selected search service and may incur charges." if kind == "search" else "Source URLs are sent to the configured fetch service; API requests may incur charges.")),
            partial(_install, kind=kind, registry=registry), default_resource=('fruitfly_agent.lab.tools.methods.web_' + kind, 'defaults.yaml'), feature_path=(TOOLS, WEB),
            parameter_paths={p.name: 'settings.' + p.name for p in params},
            network_services=lambda _parameters, _workspace, kind=kind: (f"web-{kind}-tool",),
            implementation_id="web-" + kind + ("-v6" if kind == "fetch" else "-v3"), implementation_path="fruitfly_agent/lab/tools/methods/web_" + kind + "/algorithm.py",
            documentation_path="fruitfly_agent/lab/tools/web/README.md",
            input_parameters=("backend", "api_key_env"),
            validate_parameters=_validate,
            credential_variables=partial(_credentials, kind=kind, registry=registry),
            setup=MechanismSetup(fields=("backend", "api_key_env"),
                guidance="Choose a service and optional key variable. Blank uses the current value; /clear restores the service default variable. API key input is hidden and excluded from history. Save configuration to write credentials to the workspace secret file.",
                credential_resolver=partial(_setup_credentials, kind=kind, registry=registry)),
        ))
    return tuple(native_tool(d, {'backend', 'max_response_bytes', 'max_retries', 'timeout_seconds',
        'cache_entries', 'cache_ttl_seconds', *({'max_redirects'} if d.descriptor.mechanism_id == 'web-fetch-tool' else set()), *({'max_media_items'} if any(p.name == 'max_media_items' for p in d.descriptor.parameters) else set())}) for d in result)


def _validate(parameters):
    if any(k in parameters for k in MediaSettings.__dataclass_fields__):
        MediaSettings(**{k: v for k, v in parameters.items() if k in MediaSettings.__dataclass_fields__})
    WebConfig(**{k: v for k, v in parameters.items() if k in WebConfig.__dataclass_fields__})
    name = parameters.get("api_key_env", "")
    if not isinstance(name, str) or name and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("api_key_env must name an environment variable, not contain a key value")


def _credentials(parameters, *, kind, registry):
    variable = registry.get(kind, parameters["backend"]).credential_variable(parameters["api_key_env"])
    return (variable,) if variable else ()


def _setup_credentials(parameters, *, kind, registry):
    names = _credentials(parameters, kind=kind, registry=registry)
    return tuple(SetupCredential("api_key_env", "API key",
        "Enter your service's API key. Stored as " + name + "; value hidden.",
        variable=name, allow_whitespace=False) for name in names)


def _install(state, context, parameters, *, kind, registry):
    options = {k: v for k, v in parameters.items() if k in WebConfig.__dataclass_fields__}
    names = _credentials(parameters, kind=kind, registry=registry)
    key = context.secret_resolver(names[0]) if names else ""
    client = context.own(WebClient(WebConfig(**options), network_options=context.network_options(f"web-{kind}-tool")))
    if kind == "search":
        tool = create_web_search_tool(service=registry.create_search(parameters["backend"], client, key))
    else:
        media = MediaSettings(**{k: v for k, v in parameters.items() if k in MediaSettings.__dataclass_fields__})
        kwargs = {}
        view = state.components.get('media-resource-view')
        if view is None or view.writer is None:
            raise ValueError('media download requires host media reader and writer')
        media_options = {**options, 'max_response_bytes': media.media_max_response_bytes,
                         'cache_entries': media.media_cache_entries}
        media_client = context.own(WebClient(WebConfig(**media_options), network_options=context.network_options('web-fetch-tool')))
        kwargs = {'media_service': registry.create_media(media.media_backend, media_client),
                  'media_resources': view, 'resource_max_bytes': media.resource_max_bytes, 'max_media_items': media.max_media_items}
        state = state.with_component('web-media-client', media_client)
        tool = create_web_fetch_tool(service=registry.create_fetch(parameters["backend"], client, key), **kwargs)
    state = replace(state, config=replace(state.config, tools=(*state.config.tools, tool)))
    state = state.with_component("web-" + kind + "-client", client)
    return state.with_component(EXPERIMENT_BLOCKERS_COMPONENT,
        (*state.components.get(EXPERIMENT_BLOCKERS_COMPONENT, ()), "Live web " + kind + " has no frozen response snapshot"))


__all__ = ["definitions"]
