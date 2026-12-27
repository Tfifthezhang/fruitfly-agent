"""Provider-aware composition of one resolved harness profile."""

from __future__ import annotations

import hashlib
import json
from fruitfly_agent.core.observation import current_observation

from fruitfly_agent.lab.catalog import PermissionPolicy, apply_permission_policy, ProviderToolAuthorizer, TOOL_AUTHORIZATION_POLICIES
from fruitfly_agent.interactive.interaction.authorization import AuthorizationService
from fruitfly_agent.run.runtime.permissions import default_permission_policy

from dataclasses import asdict, dataclass, replace, field
from pathlib import Path
from typing import Any, Mapping

from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.runtime_spec import execution_kwargs, effective_execution
from fruitfly_agent.core.extensions.hooks import HookRegistry
from fruitfly_agent.core.context import ContextPipeline
from fruitfly_agent.core.session.storage import Session
from fruitfly_agent.lab.catalog import (
    AssemblyContext,
    LabCatalog,
    ProviderBinding,
    assemble_lab,
)
from fruitfly_agent.run.configuration import HarnessProfile
from fruitfly_agent.run.configuration.project_instructions import ProjectInstructions, PROJECT_INSTRUCTIONS_FILENAME
from fruitfly_agent.providers.registry import ProviderRegistry, default_registry
from fruitfly_agent.providers.specs import ModelSpec

from fruitfly_agent.run.configuration.resolution import resolve_profile_models
from fruitfly_agent.run.storage.artifacts import DataArtifactStore
from fruitfly_agent.run.storage.media import SessionMedia
from fruitfly_agent.run.storage.prompts import resolve_base_prompt
from .manifest import RuntimeManifest, digest_manifest as _digest
from .media import retain_tool_media
from fruitfly_agent.lab.catalog import resolve_harness, verify_runtime, configure_profile
from fruitfly_agent.improvement.contracts.text import TEXT_TARGET_PREFIX


@dataclass(frozen=True)
class RuntimeAssembly:
    config: AgentLoopConfig
    context_pipeline: ContextPipeline | None
    mechanism_ids: tuple[str, ...]
    component_ids: tuple[str, ...]
    components: Mapping[str, Any]
    model_profile: str
    manifest: RuntimeManifest
    tool_providers: Mapping[str, Any] = field(default_factory=dict)
    run_loop: Any = None


def build_runtime(
    profile: HarnessProfile,
    *,
    config_path: Path,
    catalog: LabCatalog,
    environment: Mapping[str, str],
    session: Session,
    cwd: Path,
    provider_registry: ProviderRegistry | None = None,
    resource_sink: list[Any] | None = None,
    artifact_store: DataArtifactStore | None = None,
    artifact_bindings: Mapping[str, str] | None = None,
    task_pack_sources: tuple = (),
    permission_policy: PermissionPolicy | None = None,
    tool_providers: Mapping[str, Any] | None = None,
    model_specs: Mapping[str, ModelSpec] | None = None,
    shared_authorization: Any = None,
    work_product_store: Any = None,
) -> RuntimeAssembly:
    """Build through the stable public assembly contract."""
    return build_prepared_runtime(profile, config_path=config_path, catalog=catalog, environment=environment,
        session=session, cwd=cwd, provider_registry=provider_registry, resource_sink=resource_sink,
        artifact_store=artifact_store, artifact_bindings=artifact_bindings, task_pack_sources=task_pack_sources,
        permission_policy=permission_policy, tool_providers=tool_providers, model_specs=model_specs,
        shared_authorization=shared_authorization, work_product_store=work_product_store)


def build_prepared_runtime(
    profile: HarnessProfile,
    *,
    config_path: Path,
    catalog: LabCatalog,
    environment: Mapping[str, str],
    session: Session,
    cwd: Path,
    provider_registry: ProviderRegistry | None = None,
    resource_sink: list[Any] | None = None,
    artifact_store: DataArtifactStore | None = None,
    artifact_bindings: Mapping[str, str] | None = None,
    task_pack_sources: tuple = (),
    permission_policy: PermissionPolicy | None = None,
    tool_providers: Mapping[str, Any] | None = None,
    model_specs: Mapping[str, ModelSpec] | None = None,
    shared_authorization: Any = None,
    work_product_store: Any = None,
    project_instructions: ProjectInstructions | None = None,
    personal_documents: Mapping[str, str] | None = None,
    host_actions: Mapping[str, Any] | None = None,
) -> RuntimeAssembly:
    """Build a fresh runtime; no result is applied until all installers succeed."""

    profile = configure_profile(profile, catalog)
    for source in profile.source_files:
        if source.path.startswith('package:'):
            source.check()
    prepared = dict(tool_providers or {})
    enabled = catalog.resolve(profile.mechanisms)
    expected_providers = {item.definition.descriptor.mechanism_id for item in enabled if item.definition.tool_provider is not None}
    if set(prepared) - expected_providers:
        raise ValueError('prepared tools have no enabled owner')
    for item in enabled:
        if item.definition.tool_provider is not None and item.definition.descriptor.mechanism_id not in prepared:
            raise ValueError('tool provider requires asynchronous preparation: ' + item.definition.descriptor.mechanism_id)
    resolve_harness(profile, catalog, tool_providers=prepared)
    store = artifact_store or DataArtifactStore(cwd / ".fruitfly" / "artifacts")
    media = SessionMedia(store, session)
    for reference, text in profile.artifact_contents.items():
        if store.put_text(text).artifact_id != reference:
            raise ValueError('configured artifact content identity differs')
    prompt_text, prompt_identity = resolve_base_prompt(profile.prompt, store)
    project_source = {}
    if project_instructions is not None:
        reference = store.put_text(project_instructions.source).artifact_id
        guidance = {'path': PROJECT_INSTRUCTIONS_FILENAME, 'content_hash': reference}
        if project_instructions.notice:
            guidance['notice'] = project_instructions.notice
            guidance['prompt_hash'] = 'sha256:' + hashlib.sha256(project_instructions.prompt.encode()).hexdigest()
        project_source = {'project_instructions': guidance}
        prompt_text += '\n\n## Workspace guidance (AGENTS.md)\n\n' + project_instructions.prompt
    models, selected_model_profile, main_spec = resolve_profile_models(
        profile,
        config_path,
        model_specs=model_specs,
    )
    model_roles = catalog.resolve_model_roles(profile.mechanisms,
        profile.resolved_model_roles(selected_model_profile))
    policy = permission_policy or default_permission_policy(cwd, config_path)
    if policy.workspace != cwd.resolve():
        raise ValueError("permission workspace must match runtime workspace")
    approvals = shared_authorization or AuthorizationService()
    def audit(data):
        session.append("meta", {"kind": "authorization", **data})
    process_environment = policy.prepare_environment(environment)
    main_spec.require(streaming=True)
    from .network import process_route, runtime_routes, select_model_route
    from fruitfly_agent.network.tunnel import socket_factory
    default_route, connection_routes, service_routes = runtime_routes(config_path, profile)

    def model_route(spec: ModelSpec):
        return select_model_route(spec, default_route, connection_routes)

    from .usage import ObservedProviderRegistry
    network_options = lambda spec: model_route(spec).client_options(environment)
    registry = provider_registry or default_registry(network_options=network_options)
    uses_model_routes = provider_registry is None
    if isinstance(registry, ObservedProviderRegistry) and registry.route_builtin:
        registry = registry.bind_network(network_options)
        uses_model_routes = True
    resolved_model_specs: dict[str, dict[str, Any]] = {}
    providers: dict[str, Any] = {}

    def resolve_provider(
        requested_profile: str | None,
        max_output_tokens: int | None,
    ) -> ProviderBinding:
        profile_id = requested_profile or selected_model_profile
        try:
            spec = models[profile_id]
        except KeyError as exc:
            available = ", ".join(sorted(models)) or "none"
            raise ValueError(
                f"unknown auxiliary model profile {profile_id!r} "
                f"(available: {available})"
            ) from exc
        spec.require(streaming=True)
        if max_output_tokens is not None:
            spec = replace(
                spec,
                max_output_tokens=min(spec.max_output_tokens, max_output_tokens),
            )
        binding_number = len(providers) + 1
        binding_key = "main" if binding_number == 1 else f"auxiliary-{binding_number - 1}"
        resolved_model_specs[binding_key] = {
            "profile": profile_id,
            **asdict(spec),
        }
        if spec.connection_id is None:
            resolved_model_specs[binding_key].pop('connection_id', None)
        observation = current_observation()
        if observation.model_role:
            resolved_model_specs[binding_key]['model_role'] = observation.model_role
            resolved_model_specs[binding_key]['component_id'] = observation.component_id
        elif binding_key == 'main':
            resolved_model_specs[binding_key]['model_role'] = 'executor'
        provider = registry.create(spec, environment)
        bind_media = getattr(provider, "bind_media", None)
        if callable(bind_media):
            bind_media(media.resolve)
        bind_session = getattr(provider, 'bind_session', None)
        if bind_session is not None and session is not None:
            bind_session(hashlib.sha256(str(session.path.resolve()).encode()).hexdigest())
        identity = getattr(provider, 'connection_identity', None)
        if identity is not None:
            resolved_model_specs[binding_key]['connection'] = identity
        transport_parameters = getattr(provider, "transport_parameters", None)
        if isinstance(transport_parameters, dict):
            resolved_model_specs[binding_key]["transport"] = dict(transport_parameters)
        if resource_sink is not None:
            resource_sink.append(provider)
        providers[f"provider:{binding_key}"] = provider
        return ProviderBinding(
            provider=provider,
            model=spec.model,
            profile=profile_id,
            context_window=spec.context_window,
            max_output_tokens=spec.max_output_tokens,
            identity=hashlib.sha256(json.dumps(resolved_model_specs[binding_key], sort_keys=True).encode()).hexdigest(),
        )

    main = resolve_provider(selected_model_profile, None)
    base = AgentLoopConfig(
        provider=main.provider,
        model=main.model,
        max_tokens=main_spec.max_output_tokens,
        system_prompt=prompt_text,
        context_window=main_spec.context_window,
        tools=(),
        env=None,
        session=session,
        hooks=HookRegistry(session=session),
        **execution_kwargs(profile.execution),
    )
    bindings = dict(profile.artifact_bindings if artifact_bindings is None else artifact_bindings)
    supported_bindings = {slot for definition in catalog.definitions() for slot in definition.artifact_slots}
    unsupported_bindings = sorted(set(bindings) - supported_bindings)
    if unsupported_bindings:
        raise ValueError(
            "unsupported runtime data artifact binding(s): "
            + ", ".join(unsupported_bindings)
        )
    from fruitfly_agent.run.storage.work_products import WorkProductStore
    from fruitfly_agent.run.storage.locations import SessionLocations
    work_products = work_product_store or WorkProductStore(SessionLocations(session.path).work, store)
    from fruitfly_agent.run.storage.task_state import TaskStateStore
    task_path = SessionLocations(session.path).task
    from .child_runtime import ChildRuntimeFactory
    child_factory = ChildRuntimeFactory(build=build_prepared_runtime, profile=profile,
        config_path=config_path, catalog=catalog, environment=environment, cwd=cwd,
        provider_registry=registry, artifacts=store, permission_policy=policy,
        model_specs=models, authorization=approvals, parent_path=session.path, work_products=work_products,
        project_instructions=project_instructions, personal_documents=personal_documents, host_actions=host_actions)
    assembled = assemble_lab(
        base,
        catalog=catalog,
        selections=profile.mechanisms,
        context=AssemblyContext(
            workspace=cwd, work_products=work_products,
            task_store=TaskStateStore(task_path, store, session),
            child_runtime_factory=child_factory, artifact_store=store,
            session=session,
            main_model=main.model,
            provider_resolver=resolve_provider,
            session_path=session.path,
            artifact_reader=store.read_text,
            artifact_bindings=bindings,
            resource_sink=resource_sink,
            task_pack_sources=task_pack_sources,
            process_environment=process_environment,
            secret_resolver=environment.get,
            process_route=lambda service: process_route(service_routes.get(service), environment),
            network_socket_factory=lambda service: socket_factory(service_routes.get(service, default_route)),
            network_options=lambda service: service_routes.get(service, default_route).client_options(environment),
            tool_providers=prepared,
            component_settings=profile.component_settings,
            model_roles=model_roles,
            model_metadata={name: {'model': spec.model, 'context_window': spec.context_window,
                                   'max_tokens': spec.max_output_tokens} for name, spec in models.items()},
            media_writer=media.put,
            media_reader=media.read,
            media_streams=media,
            media_capabilities=main_spec.media_capabilities,
            personal_documents=personal_documents or {},
            host_actions=host_actions or {},
        ),
    )
    # Apply host policy after all installers, so an installer cannot accidentally omit it.
    secured = apply_permission_policy(retain_tool_media(assembled.config, media),
        replace(policy, readonly_paths=(*policy.readonly_paths, task_path, session.path.resolve(), session.path.parent / (session.path.name + '.subagents'))),
        confirm=approvals.confirm, audit=audit, process_environment=process_environment)
    permission_identity = getattr(secured.tool_authorizer, 'identity', policy.identity)()
    external_policies = {name: rule for provider in prepared.values() for name, rule in provider.policies.items()}
    action_policies = assembled.components.get(TOOL_AUTHORIZATION_POLICIES, {})
    if set(external_policies) & set(action_policies):
        raise ValueError('conflicting tool authorization owners')
    external_policies.update(action_policies)
    if external_policies:
        secured = replace(secured, tool_authorizer=ProviderToolAuthorizer(secured.tool_authorizer, external_policies, approvals.confirm, audit=audit))
    assembled = replace(assembled, config=secured,
                        components={**assembled.components, "authorization": approvals})
    main_spec.require(tools=bool(assembled.config.tools), streaming=True)
    resolved = catalog.resolve(profile.mechanisms)
    from fruitfly_agent.lab.catalog import runtime_component_entries
    component_entries = runtime_component_entries(profile, catalog,
        tuple(value for key, value in assembled.components.items() if key.startswith(TEXT_TARGET_PREFIX)))
    data_artifacts = tuple(assembled.data_artifacts)
    bound_keys = {item.get("key") for item in data_artifacts}
    if bound_keys != set(bindings):
        missing = sorted(set(bindings) - bound_keys)
        raise ValueError(
            "runtime data artifact binding(s) were not consumed by an enabled "
            "mechanism: " + ", ".join(missing)
        )
    inventory = verify_runtime(resolve_harness(profile, catalog, tool_providers=prepared), assembled.config,
        tuple(value for key, value in assembled.components.items() if key.startswith(TEXT_TARGET_PREFIX)))
    host_tools = assembled.components.get('host-tools', ())
    if host_tools:
        assembled = replace(assembled, config=replace(assembled.config, tools=(*assembled.config.tools, *host_tools)))
    service_identity = tuple(dict(entry) for provider in prepared.values() for entry in provider.identity)
    manifest_version = 8 if service_identity else 7
    from fruitfly_agent.lab.catalog import configuration_inventory
    configuration_sources = tuple({key: row[key] for key in
        ('id', 'role', 'source_kind', 'content_sha256')}
        for row in sorted(configuration_inventory(profile, catalog, artifact_reader=store.read_text),
                          key=lambda row: (row['role'], row['id'])))
    network_identity = {
        'default': default_route.identity(),
        'connections': {key: value.identity() for key, value in connection_routes.items()},
        'services': {key: value.identity() for key, value in service_routes.items()},
        'model_routes': 'managed' if uses_model_routes else 'host registry',
    }
    manifest_payload: dict[str, Any] = {
        "schema_version": manifest_version,
        "harness": {**inventory.to_dict(), **project_source, 'configuration_sources': list(configuration_sources),
                    'tool_contracts': list(assembled.components.get('tool-contracts', ())),
                    **({'network': network_identity} if profile.network_file is not None else {})},
        "profile": profile.profile_id,
        "model_profile": selected_model_profile,
        "models": {
            key: resolved_model_specs[key] for key in sorted(resolved_model_specs)
        },
        "model_roles": {role: {'profile': alias, **asdict(models[alias])}
            for role, alias in sorted(model_roles.items())},
        "components": component_entries,
        "context_pipeline": (
            assembled.context_pipeline.profile.to_dict()
            if assembled.context_pipeline is not None
            else None
        ),
        "base_prompt": prompt_identity,
        "permissions": permission_identity,
        'execution': effective_execution(assembled.config),
    }
    if data_artifacts:
        manifest_payload["data_artifacts"] = [dict(item) for item in data_artifacts]
    if service_identity:
        manifest_payload['tool_services'] = list(service_identity)
    digest = _digest(manifest_payload)
    manifest = RuntimeManifest(
        schema_version=manifest_version,
        profile=profile.profile_id,
        model_profile=selected_model_profile,
        models=manifest_payload["models"],
        model_roles=manifest_payload["model_roles"],
        components=component_entries,
        context_pipeline=manifest_payload["context_pipeline"],
        data_artifacts=data_artifacts,
        base_prompt=prompt_identity,
        digest=digest,
        permissions=permission_identity,
        execution=manifest_payload['execution'],
        harness=manifest_payload['harness'],
        tool_services=service_identity,
    )
    optional_ids = tuple(
        item.definition.descriptor.mechanism_id
        for item in resolved
        if any(
            contribution.layer != "capability"
            for contribution in item.definition.descriptor.contributions
        )
    )
    return RuntimeAssembly(
        config=assembled.config,
        context_pipeline=assembled.context_pipeline,
        run_loop=(assembled.components['agent-execution-scope'].run_loop if 'agent-execution-scope' in assembled.components else None),
        mechanism_ids=optional_ids,
        component_ids=assembled.mechanism_ids,
        components={**providers, **assembled.components, 'media-resources': media, 'media-capabilities': main_spec.media_capabilities,
                    **{f"owned:{i}": value for i, value in enumerate(resource_sink or ())}},
        model_profile=selected_model_profile,
        manifest=manifest,
        tool_providers=prepared,
    )


__all__ = [
    "resolve_base_prompt",
    "RuntimeManifest",
    "RuntimeAssembly",
    "build_runtime",
]
