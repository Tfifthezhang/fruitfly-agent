"""Prepare new or recovered runtime handles without activating them."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, replace
from inspect import isawaitable
from pathlib import Path

from fruitfly_agent.improvement.contracts.optimization import TextProjection
from fruitfly_agent.core.extensions.protocols import RecoveryValidator
from fruitfly_agent.interactive import InteractiveSession
from fruitfly_agent.interactive.application import RuntimeHandle
from fruitfly_agent.interactive.contracts.runtime import RuntimeCleanupError
from fruitfly_agent.improvement.contracts.text import TEXT_TARGET_PREFIX
from fruitfly_agent.run.configuration.resolution import resolve_profile_models
from fruitfly_agent.run.configuration.profile import HarnessProfile
from fruitfly_agent.run.storage.sessions import SessionLeases
from .assembly import RuntimeAssembly
from .observations import LifecycleObservations
from fruitfly_agent.core.observation import ObservationContext, bind_observation, start_operation, FailureInfo
from fruitfly_agent.core.session.observations import session_observer
from uuid import uuid4
from .tool_providers import prepare_tool_providers
from .maintenance import RetainedRuntimeService
from .recovery import (new_session_path, check_session_manifest, record_session_manifest,
                       session_manifests)
from .media import attach_resource, load_attachment
from fruitfly_agent.run.configuration.project_instructions import (load_project_instructions,
    decode_project_instructions, PROJECT_INSTRUCTIONS_FILENAME, ProjectInstructionPolicy)
from fruitfly_agent.lab.catalog import EXECUTION_ENVIRONMENT_CHECK, EXECUTION_ENVIRONMENT_RESPONSE, EXECUTION_WORKSPACE_RESOLVER


@dataclass(frozen=True)
class PreparedRuntime:
    runtime: RuntimeAssembly
    profile: HarnessProfile
    targets: dict[str, TextProjection]
    resumed: bool


class RuntimePreparer:
    def __init__(self, *, workspace, catalog, environment, artifacts, provider_registry,
                 pinned_bindings, task_pack_sources, permission_policy, build, describe, describe_environment,
                 describe_services=None, approve_start=None, adapt_operations=None, retained_store=None, prepare_retained_profile=None, adapt_retained=None, adapt_subagents=None, use_project_instructions=False, state_root=None, personal_libraries=None, project_source_files=None,
                 instruction_policy=ProjectInstructionPolicy()):
        self.cwd = workspace
        self.catalog = catalog
        self.environment = environment
        self.artifact_store = artifacts
        self.provider_registry = provider_registry
        self.data_artifact_bindings = dict(pinned_bindings)
        self.task_pack_sources = task_pack_sources
        self.permission_policy = permission_policy
        self.build = build
        self.describe = describe
        self.describe_environment = describe_environment
        self.describe_services = describe_services
        self.approve_start = approve_start
        self.adapt_operations = adapt_operations
        self.adapt_subagents = adapt_subagents
        self.sessions = SessionLeases()
        self.retained_store = retained_store
        self.prepare_retained_profile = prepare_retained_profile
        self.adapt_retained = adapt_retained
        self.use_project_instructions = use_project_instructions
        self.instruction_policy = instruction_policy
        self.project_source_files = project_source_files
        self.state_root = state_root
        self.personal_libraries = personal_libraries

    async def open(
        self,
        *,
        selection,
        improvement_service,
        candidate_service,
        task_pack_service,
        activated,
        resume: bool,
        session_path: Path | None,
        profile_override=None,
        model_specs=None,
        environment=None,
        frozen_project_instructions=None,
        reuse_project_instructions=False,
    ) -> RuntimeHandle:
        isolated = profile_override is not None
        selection = selection if profile_override is None else replace(selection, profile=profile_override)
        if self.retained_store is not None and not isolated:
            selection = replace(selection, profile=self.prepare_retained_profile(selection.profile, self.retained_store))
        project_instructions = frozen_project_instructions or ''
        if (frozen_project_instructions is None and self.use_project_instructions
                and not isolated and not reuse_project_instructions):
            project_instructions = load_project_instructions(self.cwd)
        resolve_profile_models(selection.profile, selection.config_path, model_specs=model_specs)
        environment = self.environment if environment is None else environment
        path = session_path or new_session_path(self.cwd, state_root=self.state_root)
        lease = self.sessions.acquire(path, resume=resume)
        session = lease.session
        # Admission precedes passive writes from this preparation attempt.
        if not resume and session.read_all():
            lease.release()
            raise ValueError("session path already contains data; use --resume or a new session path")
        resources: list[object] = []
        from fruitfly_agent.run.storage.locations import SessionLocations
        observations = LifecycleObservations(session, SessionLocations(path).operations)
        context = ObservationContext(sink=observations.emit, run_id=uuid4().hex)
        with bind_observation(context):
            observed = start_operation('application.recover' if resume else 'application.prepare', origin='application')
            try:
                messages = session.messages() if resume else []
                if resume:
                    known_manifests = session_manifests(session)
                    if (isolated or reuse_project_instructions) and self.use_project_instructions and known_manifests:
                        source = known_manifests[-1].get('harness', {}).get('project_instructions')
                        if source is not None:
                            project_instructions = self.artifact_store.read_text(source['content_hash'])
                    for manifest in known_manifests:
                        project = manifest.get('harness', {}).get('project_instructions')
                        if project is not None:
                            self.artifact_store.read_text(project['content_hash'])
                        for service in manifest.get('tool_services', ()):
                            # read_text verifies the content-addressed artifact before any new service starts.
                            self.artifact_store.read_text(service['artifact'])
                            if service['digest'] != service['artifact']:
                                raise ValueError('external tool declaration artifact differs from recorded identity')
                if resume and not messages and not lease.shared:
                    raise ValueError("nothing to resume")
                guidance = self.instruction_policy.prepare(project_instructions)
                artifact_bindings = {**selection.profile.artifact_bindings, **self.data_artifact_bindings}
                profile = selection.profile
                from .network import runtime_routes
                default_route, _, service_routes = runtime_routes(selection.config_path, profile)
                prepared_tools = await prepare_tool_providers(profile, self.catalog,
                    workspace=self.cwd, environment=environment, approve_start=self.approve_start,
                    resources=resources, artifacts=self.artifact_store,
                    network_environment=lambda service: service_routes.get(service, default_route).process_environment(dict(environment)))
                from fruitfly_agent.lab.catalog import personal_source_loaders
                personal = self.personal_libraries.snapshot(source_loaders=personal_source_loaders(profile, self.catalog)) if self.personal_libraries is not None and (not isolated or resume) else {}
                content_diagnostics: list[str] = []
                if self.state_root is not None and not isolated:
                    from fruitfly_agent.lab.catalog import prepare_content_inputs
                    profile = await asyncio.to_thread(prepare_content_inputs, profile, self.catalog, self.cwd, personal, self.project_source_files, content_diagnostics)

                retained = None
                approvals = None

                async def request_skill_install(source, scope, checksum, signal):
                    if retained is None or approvals is None:
                        raise RuntimeError('Skill installation is unavailable')
                    return await retained.confirm_skill_install(source, scope, checksum, approvals.confirm, signal)

                runtime = self.build(
                    profile,
                    config_path=selection.config_path,
                    catalog=self.catalog,
                    environment=environment,
                    session=session,
                    cwd=self.cwd,
                    provider_registry=self.provider_registry,
                    resource_sink=resources,
                    artifact_store=self.artifact_store,
                    artifact_bindings=artifact_bindings,
                    task_pack_sources=self.task_pack_sources,
                    permission_policy=self.permission_policy,
                    tool_providers=prepared_tools,
                    model_specs=model_specs,
                    project_instructions=guidance,
                    personal_documents=personal,
                    host_actions={'request-skill-install': request_skill_install}
                        if self.retained_store is not None and (not isolated or resume) else {},
                )
                runtime = replace(runtime, components={**runtime.components, 'personal-documents': personal,
                    'content-diagnostics': tuple(content_diagnostics)})
                if resume:
                    check_session_manifest(session, runtime, resume=True)
                runtime = replace(runtime, config=replace(runtime.config,
                    on_observation=observations.before_run(runtime.config.on_observation)))
                saved = session_manifests(session)
                reset_projection = False
                if resume and saved and (
                    saved[-1].get("components") != runtime.manifest.to_dict()["components"]
                    or saved[-1].get("context_pipeline") != runtime.manifest.context_pipeline
                ):
                    # Rebuild projections from canonical facts when context/tool implementations change.
                    messages = session.canonical_messages()
                    reset_projection = True
                if resume:
                    for component in runtime.components.values():
                        if isinstance(component, RecoveryValidator):
                            component.validate_recovery(tuple(messages))
                visible_mechanism_ids, details, tool_categories = self.describe(runtime)
                from fruitfly_agent.core.loop import run_agent_loop
                interaction = InteractiveSession(
                    runtime.config,
                    run_loop=runtime.run_loop or run_agent_loop,
                    context_pipeline=runtime.context_pipeline,
                    messages=messages,
                    working_directory=self.cwd,
                    session_path=path,
                    mechanisms=visible_mechanism_ids,
                    mechanism_details=details,
                    tool_categories=tool_categories,
                    execution_environment=self.describe_environment(runtime),
                    tool_services=(lambda: self.describe_services(runtime)) if self.describe_services is not None else None,
                    load_attachment=lambda path: load_attachment(path, workspace=self.cwd,
                        capabilities=runtime.components['media-capabilities'],
                        attachment=runtime.components['attachment-reader']),
                    media_capabilities=runtime.components['media-capabilities'],
                    register_media=runtime.components['media-resources'].put,
                    vision='image' in runtime.manifest.models['main']['capabilities']['input_modalities'],
                )
                context = replace(context, model_activity=interaction.emit_model_activity)
                operations = runtime.components.get('managed-operations')
                operation_service = self.adapt_operations(operations, interaction.emit_frontend_event) if operations is not None and self.adapt_operations is not None else None
                approvals = runtime.components["authorization"]
                approvals.emit = interaction.emit_frontend_event
                def release():
                    try:
                        observations.close()
                    finally:
                        lease.release()

                if self.retained_store is not None:
                    async def emit_maintenance_activity(*, phase, subject, batch, total, text):
                        from fruitfly_agent.interactive.contracts.events import AuxiliaryModelActivity
                        await interaction.emit_frontend_event(AuxiliaryModelActivity(run_id='', phase=phase,
                            subject=subject, batch=batch, total=total, text=text))
                    retained = RetainedRuntimeService(session=session, session_id=str(path.resolve()),
                        components=runtime.components, store=self.retained_store, enabled=False,
                        workspace=self.cwd, personal_libraries=self.personal_libraries, execution_env=runtime.config.env,
                        conditions_id=runtime.manifest.to_dict()['digest'], emit_activity=emit_maintenance_activity)
                    runtime = replace(runtime, components={**runtime.components, 'retained-state-service': retained})
                    resources.append(retained)
                if self.retained_store is not None:
                    runtime = replace(runtime, components={**runtime.components,
                        'persistent-state-snapshots': (*runtime.components.get('persistent-state-snapshots', ()), self.retained_store)})
                resolver = runtime.components.get(EXECUTION_WORKSPACE_RESOLVER)
                project_roots = tuple(dict.fromkeys(root for item in self.catalog.resolve(profile.mechanisms)
                    if item.definition.project_sources is not None
                    for root in item.definition.project_sources(item.parameters)))
                async def resolve_workspace(requested):
                    roots = (*project_roots, PROJECT_INSTRUCTIONS_FILENAME) if self.use_project_instructions else project_roots
                    binding = await resolver(requested, source_roots=roots)
                    instructions = decode_project_instructions(binding.source_files.get(PROJECT_INSTRUCTIONS_FILENAME, b''))
                    return replace(binding, instructions=instructions)
                handle = RuntimeHandle(
                    session=interaction,
                    execution_environment_check=runtime.components.get(EXECUTION_ENVIRONMENT_CHECK),
                    execution_environment_response=runtime.components.get(EXECUTION_ENVIRONMENT_RESPONSE),
                    execution_workspace_resolver=resolve_workspace if resolver is not None else None,
                    manifest=runtime.manifest.to_dict(),
                    components=runtime.components,
                    close_callback=release,
                    improvement=improvement_service,
                    candidate_activation=candidate_service,
                    candidates=candidate_service,
                    task_packs=task_pack_service,
                    authorization=approvals,
                    operations=operation_service,
                    attach_resource=lambda path: attach_resource(path, workspace=self.cwd,
                        media=runtime.components['media-resources'], view=runtime.components['media-resource-view']),
                    task_progress=runtime.components.get('task-progress'),
                    subagents=self.adapt_subagents(runtime.components['subagent-monitor'])
                        if self.adapt_subagents is not None and 'subagent-monitor' in runtime.components else None,
                    observation_context=context,
                    maintenance=retained, retained_state=self.adapt_retained(retained) if retained is not None and self.adapt_retained is not None else None,
                )
                targets = {key[len(TEXT_TARGET_PREFIX):]: value for key, value in runtime.components.items()
                           if key.startswith(TEXT_TARGET_PREFIX)}
                if any(not isinstance(value, TextProjection) for value in targets.values()):
                    raise TypeError("named text targets must implement TextProjection")

                def activate():
                    with session.transaction():
                        record_session_manifest(session, runtime, messages=messages if reset_projection else None)
                        activated(PreparedRuntime(runtime, profile, targets, resume))
                    if retained is not None:
                        retained.activate()
                    if not resume:
                        observations.activate()
                handle.activate_callback = activate
                observed.finish()
                return handle
            except BaseException as exc:
                if isinstance(exc, asyncio.CancelledError):
                    observed.state = 'cancelled'
                else:
                    observed.fail(FailureInfo('application', observed.event.stage, evidence_kind='exception_type', exception_type=type(exc).__name__))
                observed.finish()
                try:
                    await _close_resources(resources)
                finally:
                    try:
                        observations.close()
                    finally:
                        lease.release()
                raise


async def _close_resources(resources: list[object]) -> None:
    seen: set[int] = set()
    errors: list[Exception] = []
    for resource in reversed(resources):
        if id(resource) in seen:
            continue
        seen.add(id(resource))
        close = getattr(resource, "close", None)
        if close is None:
            continue
        try:
            result = close()
            if isawaitable(result):
                await result
        except Exception as exc:
            errors.append(exc)
    if errors:
        raise RuntimeCleanupError(f'runtime cleanup failed: {errors[0]}') from errors[0]

