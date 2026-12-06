"""Construct only a requested research model role; no task environment starts."""
from dataclasses import asdict
from pathlib import Path
import os
from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.lab.catalog import builtin_catalog, load_system_config, prepare_agent_config, resolve_execution_conditions
from fruitfly_agent.lab.catalog import RoleProvider
from fruitfly_agent.providers.registry import default_registry, load_model_specs
from fruitfly_agent.providers.config import load_env
from fruitfly_agent.providers.workspace import WorkspacePaths
from fruitfly_agent.run.configuration.resolution import model_catalog_path
from fruitfly_agent.improvement.contracts.versions import content_hash, canonical_json


class ResearchRoles:
    def __init__(self, workspace, config_path, *, profile=None, registry=None, environment=None, overrides=None):
        self.workspace, self.config_path = Path(workspace).resolve(), Path(config_path).resolve()
        self.catalog = builtin_catalog()
        from fruitfly_agent.run.extensions import configured_extensions
        extensions = configured_extensions(self.config_path, profile_id=profile)
        self.extensions = extensions
        if extensions.registrations:
            self.catalog = extensions.catalog(self.catalog)
        self.profile = load_system_config(self.config_path, catalog=self.catalog).select(profile)
        self.model_path = model_catalog_path(self.profile, self.config_path)
        self.specs = load_model_specs(*self.profile.model_sources(self.config_path))
        self.environment = {**load_env(WorkspacePaths(self.workspace).secret_file()),
            **(dict(os.environ) if environment is None else environment)}
        from fruitfly_agent.run.runtime.network import runtime_routes, select_model_route
        default_route, routes, self.service_routes = runtime_routes(self.config_path, self.profile)
        self.registry = registry or default_registry(network_options=lambda spec:
            select_model_route(spec, default_route, routes).client_options(self.environment))
        self.network_options = lambda service: self.service_routes.get(service, default_route).client_options(self.environment)
        self.providers = []
        self.overrides = dict(overrides or {})

    def alias(self, role):
        selected = self.overrides.get(role, self.profile.model_roles.get(role))
        if isinstance(selected, str):
            if selected not in self.specs:
                raise ValueError('unknown research model alias: ' + selected)
            return selected
        executor = self.overrides.get('executor', self.profile.model_profile)
        if not executor:
            if len(self.specs) != 1:
                raise ValueError('select the executor alias for inherited research roles')
            executor = next(iter(self.specs))
        alias = self.overrides.get(role, self.profile.resolved_model_roles(executor).get(role, executor))
        if alias not in self.specs:
            raise ValueError('unknown research model alias: ' + alias)
        return alias

    def configuration(self, role, *, resources=None, tools=True):
        alias = self.alias(role)
        spec = self.specs[alias]
        spec.require(streaming=True, tools=tools)
        provider = None
        def binding():
            nonlocal provider
            if provider is None:
                actual = self.registry.create(spec, self.environment)
                (self.providers if resources is None else resources).append(actual)
                provider = RoleProvider(actual, 'component-improvement', role)
            return provider
        class DeferredProvider:
            def __call__(self, view, *, signal=None):
                return binding()(view, signal=signal)
            def __getattr__(self, name):
                return getattr(binding(), name)
        from fruitfly_agent.runtime_spec import execution_kwargs
        return prepare_agent_config(AgentLoopConfig(provider=DeferredProvider(),
            model=spec.model, max_tokens=spec.max_output_tokens, context_window=spec.context_window,
            **execution_kwargs(resolve_execution_conditions(self.profile, self.catalog))))

    def provider_binding(self, alias, maximum=None, *, resources):
        from dataclasses import replace
        from fruitfly_agent.lab.catalog import ProviderBinding
        spec = self.specs[alias or self.alias('executor')]
        if maximum is not None:
            spec = replace(spec, max_output_tokens=min(spec.max_output_tokens, maximum))
        provider = self.registry.create(spec, self.environment)
        resources.append(provider)
        return ProviderBinding(provider, spec.model, alias or self.alias('executor'),
            spec.context_window, spec.max_output_tokens, content_hash(canonical_json(asdict(spec))))

    def runtime_factory(self, role, directory, artifacts, settings, *, parts=None):
        from .research_runtime import ResearchRuntimeFactory
        return ResearchRuntimeFactory(self, role, directory, artifacts, settings, parts=parts)

    def identity(self, role):
        alias = self.alias(role)
        return content_hash(canonical_json(asdict(self.specs[alias])))

    async def aclose(self):
        import inspect
        for provider in reversed(self.providers):
            close = getattr(provider, 'aclose', None) or getattr(provider, 'close', None)
            if close:
                result = close()
                if inspect.isawaitable(result):
                    await result
        self.providers.clear()
