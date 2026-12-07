"""Compose explicit Run services and expose the Application runtime factory."""
from __future__ import annotations
from dataclasses import replace
import json
from pathlib import Path
from typing import Any, Mapping

from fruitfly_agent.improvement.contracts.optimization import TextProjection, RetainedDocuments
from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.interactive import ResumableSession
from fruitfly_agent.interactive.application import RuntimeHandle
from fruitfly_agent.improvement.contracts.versions import STATE_SNAPSHOTS_COMPONENT, EXPERIMENT_BLOCKERS_COMPONENT
from fruitfly_agent.lab.catalog import LabCatalog, builtin_catalog, PermissionPolicy
from fruitfly_agent.lab.base_prompt import DEFAULT_PROMPT_ID
from fruitfly_agent.lab.improvement.api import SearchActivitySource
from fruitfly_agent.lab.improvement.tasks import TASK_PACK_COMPONENT, TaskSnapshotStore
from fruitfly_agent.providers.registry import ProviderRegistry

from .profiles import RunConfigurationController
from .configuration.resolution import HarnessSelection, resolve_harness_selection
from .configuration.model_setup import RunModelSetup
from .configuration.credentials import CredentialDraft
from .configuration.paths import DailyConfigurationPaths
from .configuration.mechanism_setup import RunMechanismSetup
from .configuration.profile import HarnessProfile
from .storage.artifacts import DataArtifactStore
from .storage.candidates import CandidateRecord, CandidateStore
from .storage.improvement_runs import ImprovementRunStore
from .runtime.assembly import build_prepared_runtime
from .runtime.manifest import RuntimeManifest
from .runtime.preparation import RuntimePreparer, PreparedRuntime
from .adapters.operations import ManagedOperationAdapter
from .adapters.subagents import SubagentMonitorAdapter
from .runtime.recovery import (check_session_manifest, discover_resumable_sessions,
    new_session_path, record_session_manifest, resolve_session_path)
from .improvement.candidates import RunCandidates
from .improvement.startup_versions import RunStartupVersions
from .improvement.versions import RunVersions
from .improvement.execution_host import RunExecutionHost
from .storage.experience import ExperienceStore
from .storage.retained_state import RetainedStateStore
from .storage.personal_libraries import PersonalLibraries, project_documents
from .adapters.retained_state import RetainedStateAdapter
from .improvement.state_updates import retained_profile
from .adapters.improvement import RunImprovementService
from .adapters.candidates import RunCandidateService
from .adapters.task_packs import RunTaskPackService
from .adapters.runtime import describe_runtime, describe_execution_environment, describe_tool_services
from fruitfly_agent.interactive.contracts.tool_services import ToolServiceStartPlan, ToolServiceStartupApproval
from fruitfly_agent.interactive.contracts.improvement import ImprovementTargetView


class RunApplicationFactory:
    """Composition root; each service owns its own business state."""

    def __init__(
        self,
        *,
        cwd: Path,
        environment: Mapping[str, str],
        config_path: str | None = None,
        profile_id: str | None = None,
        catalog: LabCatalog | None = None,
        provider_registry: ProviderRegistry | None = None,
        data_artifact_bindings: Mapping[str, str] | None = None,
        allow_incomplete: bool = False,
        task_pack_sources: tuple = (),
        permission_policy: PermissionPolicy | None = None,
        improvement_bindings=None,
        tool_service_startup_approval: ToolServiceStartupApproval | None = None,
        extensions=None,
        retained_state_enabled: bool = True,
        connection_service=None,
        user_root: Path | None = None,
        use_project_instructions: bool = False,
        daily_paths: DailyConfigurationPaths | None = None,
        execution_workspace=None,
    ) -> None:
        self.cwd = cwd.resolve()
        self.user_root = (Path(user_root) if user_root is not None else self.cwd / '.fruitfly').expanduser().resolve()
        from fruitfly_agent.providers.connections.service import ConnectionService
        self.connection_service = connection_service or ConnectionService(store=getattr(provider_registry, 'credential_store', None))
        self.retained_state_enabled = retained_state_enabled
        self.use_project_instructions = use_project_instructions
        self.daily_paths = daily_paths
        self.execution_workspace = execution_workspace
        self.refresh_requires_idle_maintenance = daily_paths is None
        self.state_root = daily_paths.workspace_state if daily_paths is not None else None
        self.personal_libraries = (PersonalLibraries(daily_paths.personal_root)
                                   if daily_paths is not None and retained_state_enabled else None)
        self._base_catalog = catalog or builtin_catalog()
        self._base_improvement_bindings = improvement_bindings
        from .runtime.permissions import default_permission_policy
        self.permission_policy = permission_policy or default_permission_policy(self.cwd, config_path, user_root=self.user_root,
            secret_path=daily_paths.secrets if daily_paths is not None else None,
            private_root=daily_paths.personal_root if daily_paths is not None else None)
        if extensions is None:
            from .extensions import configured_extensions
            extension_config = Path(config_path).expanduser() if config_path is not None else self.cwd / '.fruitfly/config.yaml'
            if not extension_config.is_absolute():
                extension_config = self.cwd / extension_config
            loaded = configured_extensions(extension_config, profile_id=profile_id)
            extensions = loaded if loaded.registrations else None
        self.extensions = extensions
        self.improvement_bindings = extensions.bindings(improvement_bindings) if extensions is not None else improvement_bindings
        self.tool_service_startup_approval = tool_service_startup_approval
        self.task_pack_sources = tuple(task_pack_sources)
        self._task_snapshots = TaskSnapshotStore(self.cwd)
        self.environment = dict(environment)
        self._requested_config_path = config_path
        self._requested_profile_id = profile_id
        self.catalog = extensions.catalog(catalog or builtin_catalog()) if extensions is not None else (catalog or builtin_catalog())
        self.catalog.require_optimization()
        self.provider_registry = provider_registry
        self.data_artifact_bindings = dict(data_artifact_bindings or {})
        legacy_artifacts = self.cwd / '.fruitfly' / 'artifacts'
        self.artifact_store = (DataArtifactStore(self.state_root / 'artifacts')
                               if self.state_root is not None else DataArtifactStore(legacy_artifacts))
        candidate_root = (self.cwd / ".fruitfly" / "improvement" / "candidates").resolve()
        try:
            candidate_root.relative_to(self.cwd)
        except ValueError as exc:
            raise ValueError("candidate store must stay inside the workspace") from exc
        self.candidate_store = CandidateStore(
            candidate_root,
            self.artifact_store,
        )
        self._allow_incomplete = allow_incomplete
        self._current_runtime_manifest: RuntimeManifest | None = None
        self._current_components: Mapping[str, Any] = {}
        self._current_runtime_config: AgentLoopConfig | None = None
        self._active_profile: HarnessProfile | None = None
        self._current_targets: dict[str, TextProjection] = {}
        self._selection = self._resolve()
        self._bind_personal_sources(self._selection.profile)
        self._configuration = RunConfigurationController(
            self._selection,
            self.catalog,
            self.artifact_store,
            read_only=self.read_only_configuration,
            secret_resolver=self.environment.get if self.read_only_configuration else None,
            default_config_path=(self.daily_paths.personal_root / "default-config.yaml" if self.daily_paths is not None else self.cwd / ".fruitfly/default-config.yaml"),
        )
        if not self.read_only_configuration:
            self._configure_setup()

        from hashlib import sha256
        retained_scope = sha256((str(self.selection.config_path) + ':' + self.selection.profile.profile_id).encode()).hexdigest()[:24]
        retained_directory = '.fruitfly/retained/' + retained_scope
        workspace_store = RetainedStateStore(
            self.cwd / retained_directory, self.artifact_store, snapshot_directory=retained_directory,
        )
        from .storage.retained_scopes import RetainedScopes
        from fruitfly_agent.lab.catalog import configuration_surfaces
        surfaces = configuration_surfaces(self.catalog)
        self._bind_personal_sources(self.selection.profile)

        dedicated = {name: RetainedStateStore(
            daily_paths.workspace_state / 'state' /
                surface.storage_directory, self.artifact_store,
            snapshot_directory='.fruitfly/' + surface.storage_directory)
            for name, (_, surface) in surfaces.items()
            if daily_paths is not None and surface.storage_directory is not None}
        retained_artifacts = self.artifact_store if daily_paths is not None else DataArtifactStore(self.user_root / 'artifacts')
        memory_store: RetainedStateStore
        if daily_paths is not None:
            from .storage.markdown_memory import MarkdownMemoryStore
            memory_store = MarkdownMemoryStore(self.user_root / 'memory', retained_artifacts,
                directory=self.cwd / '.fruitfly/memory', snapshot_directory='.fruitfly/retained/user',
                source_files=execution_workspace.source_files if execution_workspace is not None else None)
        else:
            memory_store = RetainedStateStore(self.user_root / 'memory', retained_artifacts,
                snapshot_directory='.fruitfly/retained/user')
        self.retained_store = RetainedScopes(workspace_store, memory_store,
            {name for name, (_, surface) in surfaces.items() if surface.storage_scope == 'user'},
            dedicated=dedicated)
        self._preparer = RuntimePreparer(
            workspace=self.cwd, catalog=self.catalog, environment=self.environment,
            artifacts=self.artifact_store, provider_registry=self.provider_registry,
            pinned_bindings=self.data_artifact_bindings, task_pack_sources=self.task_pack_sources,
            permission_policy=self.permission_policy,
            use_project_instructions=use_project_instructions,
            state_root=self.state_root,
            project_source_files=execution_workspace.source_files if execution_workspace is not None else None,
            personal_libraries=self.personal_libraries,
            describe=lambda runtime: describe_runtime(runtime, self.catalog),
            describe_environment=describe_execution_environment,
            describe_services=describe_tool_services,
            adapt_operations=ManagedOperationAdapter, adapt_subagents=SubagentMonitorAdapter,
            retained_store=self.retained_store if self.retained_state_enabled else None,
            prepare_retained_profile=lambda profile, store: retained_profile(profile, store, catalog=self.catalog), adapt_retained=RetainedStateAdapter,
            approve_start=self._approve_tool_service,
            build=lambda *args, **kwargs: build_prepared_runtime(
                *args, **{**kwargs, "provider_registry": self.provider_registry}),
        )
        self._compose_improvement()

    async def _approve_tool_service(self, plan):
        if self.tool_service_startup_approval is None:
            return False
        return await self.tool_service_startup_approval(ToolServiceStartPlan(plan.name, plan.command,
            plan.arguments, plan.working_directory, plan.environment_names))

    @property
    def read_only_configuration(self) -> bool:
        baseline = (self.daily_paths.personal_root / "default-config.yaml" if self.daily_paths is not None else self.cwd / ".fruitfly/default-config.yaml")
        return self._selection.config_path.resolve() == baseline.resolve()

    def _bind_personal_sources(self, profile):
        if self.personal_libraries is not None:
            from fruitfly_agent.lab.catalog import personal_source_loaders
            self.personal_libraries.source_loaders = personal_source_loaders(profile, self.catalog)

    def _configure_setup(self):
        self._configuration.model_setup = RunModelSetup(
            config_path=self._configuration.config_path, current_profile=self._configuration.profile,
            stage_profile=self._configuration.stage_profile, workspace=self.cwd, environment=self.environment,
            registry=self.provider_registry, connection_service=self.connection_service,
            writable_catalog_root=self.daily_paths.config.parent if self.daily_paths is not None and
                not self.daily_paths.config.is_relative_to(self.cwd) else self.cwd,
            credentials=CredentialDraft(self.cwd, self.environment,
                path=self.daily_paths.secrets if self.daily_paths is not None else None),
        )
        self._configuration.mechanism_setup = RunMechanismSetup(
            catalog=self.catalog, current_profile=self._configuration.profile,
            stage_profile=self._configuration.stage_profile, enable=self._configuration.set_mechanism,
            credentials=self._configuration.model_setup.credentials,
        )

    def _compose_improvement(self):
        from fruitfly_agent.lab.catalog import normalize_configuration_binding
        self._experience_store = ExperienceStore(self.cwd / '.fruitfly/improvement/experience.json')
        self._versions = RunVersions(
            workspace=self.cwd, artifacts=self.artifact_store, manifest=self.system_manifest,
            improvement_identity=self.improvement_identity,
            restore_improvement_identity=self.restore_improvement_identity,
            normalize_configuration=lambda key, text: normalize_configuration_binding(key, text, self.catalog, grouped=True),
            state_sources=lambda: (*self._current_components.get(STATE_SNAPSHOTS_COMPONENT, ()), self._experience_store),
        )
        self._candidate_service = RunCandidates(
            workspace=self.cwd, store=self.candidate_store, artifacts=self.artifact_store,
            scope=self.candidate_scope, profile=lambda: self.selection.profile,
            resolved_profile=lambda: self._resolve().profile,
            configuration=lambda: self.configuration,
            active_manifest=lambda: self._current_runtime_manifest,
            active_profile=lambda: self._active_profile,
            target=lambda identity: self._current_targets.get(identity),
            pinned_bindings=self.data_artifact_bindings,
            prepare_runtime=self._prepare_profile, reload_configuration=self.reload_configuration,
            version_guard=self.check_candidate_version,
            activation_guard=self.check_candidate_runtime,
        )
        from dataclasses import fields
        from fruitfly_agent.lab.improvement.api import StageBindings
        pipeline_bindings = self.improvement_bindings or StageBindings()
        self._execution_host = RunExecutionHost(
            workspace=self.cwd, artifacts=self.artifact_store, experience=self._experience_store,
            manifest=self.system_manifest, version=self.system_version,
            config=lambda: self._current_runtime_config, targets=lambda: tuple(self._current_targets.values()),
            tasks=self.task_pack_catalog, publish=self.publish_component_candidate,
            resource_factories=lambda: self._current_components.get('execution-resources', {}),
            **{f.name: getattr(pipeline_bindings, f.name) for f in fields(pipeline_bindings)})
        from fruitfly_agent.lab.improvement.api import ORGANIZER_CONFIG, EDITOR_CONFIG, ASSESSOR_CONFIG, EDITOR_INSTRUCTIONS, SETTINGS, SYSTEM_SETTINGS
        def role_runtime(role):
            from fruitfly_agent.run.improvement.roles import ResearchRoles
            roles = ResearchRoles(self.cwd, self.selection.config_path,
                profile=self.selection.profile.profile_id, registry=self.provider_registry, environment=self.environment)
            roles.profile = self._active_profile or self._resolve().profile
            return roles.runtime_factory(role, self.cwd / '.fruitfly/improvement/roles' / role,
                self.artifact_store, self._execution_host.evidence_settings)
        self._execution_host.role_runtime_factory = role_runtime
        self._execution_host.defaults = lambda: self._current_components.get(SETTINGS, {})
        self._execution_host.editor_configuration = lambda: self._current_components.get(EDITOR_CONFIG, self._current_runtime_config)
        self._execution_host.organizer_configuration = lambda: self._current_components.get(ORGANIZER_CONFIG, self._current_runtime_config)
        self._execution_host.assessor_configuration = lambda: self._current_components.get(ASSESSOR_CONFIG, self._current_runtime_config)
        self._execution_host.editor_instructions = lambda: self._current_components.get(EDITOR_INSTRUCTIONS)
        self._execution_host.system_settings = lambda: self._current_components.get(SYSTEM_SETTINGS, {})
        self._execution_host.prepare_materialization = self.prepare_candidate_materialization
        self._improvement_service = RunImprovementService(
            jobs=self._execution_host, activity=self.improvement_activity, cancel=self.cancel_improvement,
            runs=ImprovementRunStore(self.cwd), scope=self.candidate_scope,
        )
        self._candidate_adapter = RunCandidateService(
            workspace=self.cwd, candidates=self._candidate_service,
            artifacts=self.artifact_store, scope=self.candidate_scope,
            prepare_candidate=lambda manifest, candidate_id: self.prepare_candidate(manifest, candidate_id),
        )

        self._task_pack_service = RunTaskPackService(
            task_catalog=self.task_pack_catalog, selected_target=self.improvement_target_id,
            task_projection=self.task_material_target,
        )

    @property
    def selection(self) -> HarnessSelection:
        return self._selection

    @property
    def configuration(self) -> RunConfigurationController:
        return self._configuration

    def reload_configuration(self) -> None:
        previous = self._requested_config_path, self._requested_profile_id
        self._requested_config_path = str(self._selection.config_path)
        self._requested_profile_id = None
        try:
            selection = self._resolve()
        except (OSError, TypeError, ValueError):
            self._requested_config_path, self._requested_profile_id = previous
            raise
        self._selection = selection
        self._bind_personal_sources(self._selection.profile)
        self._configuration = RunConfigurationController(
            self._selection,
            self.catalog,
            self.artifact_store,
            read_only=self.read_only_configuration,
            secret_resolver=self.environment.get if self.read_only_configuration else None,
            default_config_path=(self.daily_paths.personal_root / "default-config.yaml" if self.daily_paths is not None else self.cwd / ".fruitfly/default-config.yaml"),
        )
        if not self.read_only_configuration:
            self._configure_setup()

    def replacement_extensions(self):
        """Build a new host without changing the active host or its resources."""
        from .extensions import load_extensions
        from fruitfly_agent.runtime_spec import load_harness_config
        profile = load_harness_config(self.selection.config_path).select(self.selection.profile.profile_id)
        configured = set(self.selection.profile.extensions)
        extra = tuple(v['source'] for v in self.extensions.identities if v['source'] not in configured) if self.extensions else ()
        extensions = load_extensions((*profile.extensions, *extra), workspace=self.cwd)
        replacement = RunApplicationFactory(cwd=self.cwd, environment=self.environment,
            config_path=str(self.selection.config_path), profile_id=profile.profile_id,
            catalog=self._base_catalog, provider_registry=self.provider_registry,
            data_artifact_bindings=self.data_artifact_bindings, task_pack_sources=self.task_pack_sources,
            permission_policy=self.permission_policy, improvement_bindings=self._base_improvement_bindings,
            tool_service_startup_approval=self.tool_service_startup_approval, extensions=extensions,
            retained_state_enabled=self.retained_state_enabled, connection_service=self.connection_service,
            user_root=self.user_root, use_project_instructions=self.use_project_instructions,
            daily_paths=self.daily_paths, execution_workspace=self.execution_workspace)
        replacement._preparer.sessions = self._preparer.sessions
        return replacement

    def new_session_path(self) -> Path:
        return new_session_path(self.cwd, state_root=self.state_root)

    def prepare_workspace_storage(self) -> None:
        if self.daily_paths is not None:
            from .storage.locations import ProjectIdentity, record_project
            identity = (ProjectIdentity.local(self.cwd) if self.execution_workspace is None else
                        ProjectIdentity('remote-' + self.execution_workspace.identity,
                                        self.execution_workspace.directory, 'remote'))
            record_project(self.daily_paths.workspace_state, identity)
            active = self.retained_store.user
            if self.retained_state_enabled:
                active.materialize_checkpoint()

    def resumable_sessions(self, *, current_path: Path) -> tuple[ResumableSession, ...]:
        return discover_resumable_sessions(self.cwd, current_path=current_path, state_root=self.state_root,
                                           include_legacy=self.execution_workspace is None)

    def resumable_sessions_progress(self, *, current_path: Path, on_update):
        return discover_resumable_sessions(self.cwd, current_path=current_path, on_update=on_update,
                                           state_root=self.state_root, include_legacy=self.execution_workspace is None)

    def _resolve(self) -> HarnessSelection:
        selection = resolve_harness_selection(
            cwd=self.cwd,
            config_path=self._requested_config_path,
            profile_id=self._requested_profile_id,
            environment=self.environment,
            catalog=self.catalog,
            default_path=self.daily_paths.config if self.daily_paths is not None else None,
            allow_incomplete=self._allow_incomplete and not (
                self._requested_config_path is not None and
                (self.cwd / self._requested_config_path).resolve() == (self.cwd / ".fruitfly/default-config.yaml").resolve()),
        )
        if self.execution_workspace is not None:
            from fruitfly_agent.lab.catalog import MechanismSelection
            binding = self.execution_workspace
            mechanisms = tuple(
                MechanismSelection(item.mechanism_id, enabled=item.enabled,
                    parameters={**item.parameters, binding.parameter: binding.directory})
                if item.mechanism_id == binding.mechanism else item
                for item in selection.profile.mechanisms)
            selection = replace(selection, profile=replace(selection.profile, mechanisms=mechanisms))
        return selection

    def research_service(self, research_id, request, *, artifacts=None):
        """Use started runtime resources through the registered research stage service."""
        if self._current_runtime_config is None:
            raise ValueError('start the runtime before constructing execution-backed research')
        return self._execution_host.research_service(research_id, request, artifacts=artifacts)

    def improvement_activity(self):
        improver = self._improvement_service.running_improver or self._execution_host.running_improver
        return improver.progress() if isinstance(improver, SearchActivitySource) else None

    def improvement_identity(self):
        from fruitfly_agent.lab.improvement.api import SETTINGS
        return {**self._execution_host.identity(),
                'configuration': self._current_components.get(SETTINGS, {})}

    def restore_improvement_identity(self, identity, key, text):
        from fruitfly_agent.lab.catalog import restore_component_settings
        settings = restore_component_settings(identity.get('system_settings', {}), key, text, self.catalog)
        return {**identity, **self._execution_host.identity(system_settings=settings)}

    def improvement_targets(self):
        return tuple(ImprovementTargetView(c.role, c.component_id, c.label, c.available, c.reason)
                     for c in self._execution_host.workflow_configuration().components)

    def task_material_target(self, target_id):
        target = self._current_targets.get(target_id)
        return getattr(target, 'task_target_id', target_id)

    def cancel_improvement(self) -> bool:
        improver = self._improvement_service.running_improver or self._execution_host.running_improver
        return improver.cancel() if improver is not None else False

    def _target(self, active_manifest, *, target_id=None):
        target_id = target_id or self.improvement_target_id()
        try:
            target = self._current_targets[target_id]
            snapshot = target.snapshot()
            if snapshot.target_id != target_id:
                raise ValueError("target identity or text schema mismatch")
            return target
        except KeyError as exc:
            raise ValueError(f"improvement target {target_id!r} is not enabled") from exc

    def improvement_target_id(self):
        targets = [identity for identity, target in self._current_targets.items()
                   if target.snapshot().binding.kind == 'prompt']
        if len(targets) != 1:
            raise ValueError('select an explicit target when no unique prompt binding exists')
        return targets[0]

    def improvement_usage(self):
        return dict(self._execution_host.observed_usage)

    def task_pack_catalog(self):
        if self._current_runtime_config is None:
            raise RuntimeError("no active runtime")
        source = self._current_components.get(TASK_PACK_COMPONENT)
        if source is None:
            raise RuntimeError("this runtime has no task package catalog")
        return source

    async def open(self, *, resume: bool, session_path: Path | None, profile_override=None,
                   frozen_project_instructions=None) -> RuntimeHandle:
        if (self.execution_workspace is not None and session_path is not None
                and (self.state_root is None or not session_path.resolve().is_relative_to(self.state_root / 'sessions'))):
            raise ValueError('session does not belong to the active execution workspace')
        if profile_override is None:
            self.prepare_workspace_storage()
        if self.execution_workspace is not None and frozen_project_instructions is None and profile_override is None:
            frozen_project_instructions = self.execution_workspace.instructions
        return await self._preparer.open(
            selection=self.selection, improvement_service=self._improvement_service,
            candidate_service=self._candidate_adapter, task_pack_service=self._task_pack_service,
            activated=self._activated, resume=resume, session_path=session_path,
            profile_override=profile_override, frozen_project_instructions=frozen_project_instructions,
        )

    async def recover_workspace_session(self, path: Path, resolve_workspace) -> RuntimeHandle:
        instructions = None
        if self.execution_workspace is not None and resolve_workspace is not None:
            current = await resolve_workspace('.')
            if current.identity != self.execution_workspace.identity:
                raise ValueError('remote workspace identity changed before recovery')
            instructions = current.instructions
            self._preparer.project_source_files = current.source_files
            self.retained_store.user.source_files = current.source_files
        return await self.open(resume=True, session_path=path, frozen_project_instructions=instructions)

    async def prepare_retained_refresh(self, *, session_path: Path) -> RuntimeHandle | None:
        """Prepare newly persisted documents while preserving this conversation."""
        if not self.retained_state_enabled:
            return None
        libraries = self.retained_store.read()['libraries']
        active_personal = self._current_components.get('personal-documents', {})
        changed = any(
            isinstance(target := self._current_targets.get(key), RetainedDocuments)
            and project_documents(target.retained_documents, active_personal.get(key))
            != self.retained_store.artifacts.read_text(reference)
            for key, reference in libraries.items()
        )
        personal = self.personal_libraries.snapshot() if self.personal_libraries is not None else {}
        if not changed and personal == active_personal:
            return None
        profile = retained_profile(
            self._active_profile or self.selection.profile,
            self.retained_store,
            catalog=self.catalog,
        )
        return await self.open(
            resume=True, session_path=session_path, profile_override=profile,
        )

    async def prepare_retained_update(self, identity: str, *, session_path: Path) -> RuntimeHandle:
        from fruitfly_agent.lab.catalog import bind_component_changes
        from fruitfly_agent.improvement.contracts.components import ComponentBinding
        from fruitfly_agent.improvement.contracts.versions import canonical_json
        import json
        row = self.retained_store.read()['pending'].get(identity)
        if row is None or row['status'] != 'pending':
            raise ValueError('retained update is not pending')
        target = self._current_targets.get(row['key'])
        from fruitfly_agent.improvement.contracts.optimization import RetainedDocuments
        if not isinstance(target, RetainedDocuments):
            raise ValueError('retained update has no enabled document owner')
        text = self.retained_store.artifacts.read_text(row['artifact'])
        target.validate_documents(json.loads(text))
        profile = bind_component_changes(self._active_profile or self.selection.profile,
            (ComponentBinding(row['key'], 'configuration', 'component.' + row['key'],
                canonical_json({'content': {'documents': text}})),), catalog=self.catalog)
        handle = await self._preparer.open(selection=self.selection,
            improvement_service=self._improvement_service, candidate_service=self._candidate_adapter,
            task_pack_service=self._task_pack_service, activated=self._activated,
            resume=True, session_path=session_path, profile_override=profile)
        activate = handle.activate_callback
        handle.activate_callback = lambda: self.retained_store.review_with_activation(
            identity, 'commit', activate or (lambda: None))
        return handle

    async def prepare_configuration(self, *, session_path: Path) -> RuntimeHandle:
        """Prepare the draft through normal assembly; publish only on activation."""
        prepared = self.configuration.prepare_application(self.environment)
        handle = await self._preparer.open(
            selection=prepared.selection, improvement_service=self._improvement_service,
            candidate_service=self._candidate_adapter, task_pack_service=self._task_pack_service,
            activated=self._activated, resume=True, session_path=session_path,
            model_specs=prepared.models, environment=prepared.environment, reuse_project_instructions=True,
        )
        activate = handle.activate_callback

        def commit():
            prepared.commit(activate or (lambda: None))
            self._selection = prepared.selection
            self._bind_personal_sources(prepared.selection.profile)

        handle.activate_callback = commit
        return handle

    async def _prepare_profile(self, profile):
        expected = self.retained_store.read()['libraries'] if self.retained_state_enabled else {}
        project = ((self._current_runtime_manifest.harness or {}).get('project_instructions')
                   if self._current_runtime_manifest is not None else None)
        frozen = self.artifact_store.read_text(project['content_hash']) if project else ''
        handle = await self.open(resume=False, session_path=self.new_session_path(), profile_override=profile,
                                 frozen_project_instructions=frozen)
        if self.retained_state_enabled:
            from fruitfly_agent.improvement.contracts.optimization import RetainedDocuments
            active_personal = self._current_components.get('personal-documents', {})
            try:
                documents = {value.library_id: project_documents(value.retained_documents, active_personal.get(value.library_id))
                             for value in handle.components.values()
                if isinstance(value, RetainedDocuments) and (
                    value.library_id not in self._current_targets or
                    value.retained_documents != getattr(self._current_targets[value.library_id], 'retained_documents', None))}
            except ValueError:
                await handle.close()
                raise
            activate = handle.activate_callback
            handle.activate_callback = lambda: self.retained_store.adopt_with_activation(
                documents, expected, activate or (lambda: None))
        return handle

    def _activated(self, prepared: PreparedRuntime):
        runtime = prepared.runtime
        self._active_profile = prepared.profile
        self._current_runtime_manifest = runtime.manifest
        self._current_components = runtime.components
        self._current_runtime_config = runtime.config
        from fruitfly_agent.lab.improvement.api import bundle_target
        self._current_targets = dict(prepared.targets)
        if self._current_targets:
            self._current_targets['component-bundle'] = bundle_target(tuple(self._current_targets.values()))
        if not prepared.resumed:
            self._candidate_service.reconcile(runtime.manifest, self._current_targets)

    def publish_component_candidate(self, outcome, baseline, adapters):
        from fruitfly_agent.lab.improvement.api import bundle_text
        if outcome.decision is None or outcome.decision.assurance != 'verified':
            raise ValueError('persistent publication requires independent verification')
        target = self._current_targets['component-bundle']
        text = bundle_text(target, outcome.harness)
        if text == target.snapshot().text:
            return ()
        candidate = self._versions.text_candidate(outcome.plan.parent, target.snapshot(), text)
        record = self.candidate_store.create(text=text, algorithm=outcome.plan.generator_id,
            parent_manifest=self.system_manifest(), cases_digest=outcome.task.material_id,
            direction=outcome.plan.direction, seed_score=None, validation_score=None, metric_calls=len(outcome.records),
            evidence=(('Independent confirmation', 'passed'), ('Version candidate', candidate.candidate_id),
                      ('Changed axes', ', '.join(sorted({c.role for c in candidate.changes}))),
                      ('Component job', '.fruitfly/improvement/jobs/' + outcome.plan.job_id),
                      *((('Verification receipt', outcome.verification),) if outcome.verification else ())),
            snapshot=target.snapshot(), config_path=self.candidate_scope()[0], profile_id=self.candidate_scope()[1],
            task_pack_id=outcome.task.origin.partition(':')[2],
            task_pack_name=outcome.task.origin, task_pack_hash=outcome.task.material_id)
        from .storage.results import save_task_result
        save_task_result(self.cwd, record, text)
        self.compact_candidates()
        return (record,)

    def prepare_candidate_materialization(self, directory):
        from copy import deepcopy
        import json
        from dataclasses import asdict
        from fruitfly_agent.lab.catalog import bind_component_changes, materialize_system
        from fruitfly_agent.run.configuration.resolution import model_catalog_path
        profile = deepcopy(self._active_profile or self.selection.profile)
        model_path = model_catalog_path(profile, self.selection.config_path)
        from fruitfly_agent.providers.registry import model_catalog_companions
        companions = model_catalog_companions(*profile.model_sources(self.selection.config_path))
        frozen_models = directory / 'baseline-models.yaml'
        frozen_state = self._versions.snapshots.read(self.system_version().state)
        with frozen_models.open('xb') as stream:
            stream.write(model_path.read_bytes())
        def materialize(candidate, registry, destination):
            bound = bind_component_changes(profile, registry.export(candidate.harness, changed_only=False), catalog=self.catalog)
            path = materialize_system(bound, destination / 'config.yaml', catalog=self.catalog,
                artifact_reader=self.artifact_store.read_text, model_source=frozen_models, model_companions=companions,
                resources=frozen_state.files)
            (destination / 'changes.json').write_text(json.dumps({
                'parent': asdict(candidate.parent), 'candidate_id': candidate.candidate_id,
                'changed_components': candidate.changed_ids,
                'changes': [{'component_id': name, 'before': asdict(candidate.base.component(name)),
                    'after': asdict(candidate.harness.component(name))} for name in candidate.changed_ids],
                'reasons': [asdict(r) for r in candidate.reasons]},
                ensure_ascii=False, indent=2), encoding='utf-8')
            return path
        return materialize

    def candidate_scope(self):
        return str(self.selection.config_path.resolve()), self.selection.profile.profile_id

    def system_manifest(self):
        if self._current_runtime_manifest is None:
            raise RuntimeError("no active runtime")
        return self._current_runtime_manifest.to_dict()

    def system_version(self):
        blockers = self._current_components.get(EXPERIMENT_BLOCKERS_COMPONENT, ())
        if blockers:
            raise ValueError("runtime dependencies cannot be frozen: " + "; ".join(blockers))
        return self._versions.freeze()

    def check_candidate_version(self, record):
        reference = dict(record.evidence).get("Version candidate")
        if reference is None:
            return
        candidate = self._versions.versions.read_candidate(reference)
        if candidate.parent != self.system_version():
            self.candidate_store.update(record.candidate_id, status="stale")
            raise ValueError("candidate parent H/I/S changed; create a new experiment")
        target = self._current_targets.get(record.target)
        if target is None or target.snapshot().role != record.role:
            raise ValueError('candidate target is unavailable')
        target.validate(self.artifact_store.read_text(record.artifact_id))
        expected = self._versions.text_candidate(candidate.parent, target.snapshot(),
                                                  self.artifact_store.read_text(record.artifact_id))
        if candidate != expected:
            raise ValueError("candidate artifact differs from its declared version change")

    def check_candidate_runtime(self, record, manifest):
        reference = dict(record.evidence).get("Version candidate")
        if reference and dict(record.evidence).get('Experiment'):
            import json
            path = self.cwd / dict(record.evidence)["Experiment"]
            if (not path.resolve().is_relative_to(self.cwd)
                    or any(p.is_symlink() for p in (path, *path.parents))):
                raise ValueError("candidate experiment must remain in its owned workspace")
            experiment = json.loads(path.read_text(encoding="utf-8"))
            if manifest["models"] != experiment["models"] or manifest.get("permissions") != experiment["permissions"]:
                raise ValueError("prepared runtime model or permission conditions changed from the experiment")
        if reference:
            candidate = self._versions.versions.read_candidate(reference)
            if self._versions.freeze(manifest=manifest) != candidate.version:
                raise ValueError("prepared runtime differs from the verified candidate H/I/S")

    def startup_versions(self):
        from fruitfly_agent.lab.catalog import reset_artifact_binding
        return RunStartupVersions(
            config_path=lambda: self.selection.config_path,
            profile=lambda: self.selection.profile,
            active_profile=lambda: self._active_profile,
            resolved_profile=lambda: self._resolve().profile,
            configuration=lambda: self.configuration,
            artifact_slots=self.catalog.artifact_slots,
            reset_artifact=lambda profile, key: reset_artifact_binding(profile, key, self.catalog),
            store=self.candidate_store, artifacts=self.artifact_store,
            candidates=self._candidate_service,
            target=lambda identity: self._current_targets.get(identity),
            pinned_bindings=self.data_artifact_bindings,
            prepare_runtime=self._prepare_profile, reload_configuration=self.reload_configuration,
        )



    def compact_candidates(self):
        return self._candidate_service.compact_candidates()

    def candidates(self) -> tuple[CandidateRecord, ...]:
        return self._candidate_service.candidates()

    def candidate_notice(self) -> tuple[str, ...]:
        return self._candidate_service.candidate_notice()

    def acknowledge_candidate_notice(self, candidate_ids: tuple[str, ...]) -> None:
        return self._candidate_service.acknowledge_candidate_notice(candidate_ids)

    def candidate_detail(self, candidate_id: str) -> tuple[CandidateRecord, str]:
        return self._candidate_service.candidate_detail(candidate_id)

    def candidate_action(
        self, active_manifest: Mapping[str, object], candidate_id: str, action: str
    ) -> CandidateRecord:
        return self._candidate_service.candidate_action(active_manifest, candidate_id, action)

    def _check_candidate_scope(self, record):
        return self._candidate_service.check_scope(record)

    def candidate_profile(self, active_manifest, candidate_id):
        return self._candidate_service.candidate_profile(active_manifest, candidate_id)

    async def prepare_candidate(self, active_manifest, candidate_id):
        return await self._candidate_service.prepare_candidate(active_manifest, candidate_id)

    def verified_candidate(self, record, policy_id):
        self._candidate_service.check_scope(record)
        self.check_candidate_version(record)
        return self._execution_host.verified_candidate(record, policy_id)


__all__ = ["RunApplicationFactory", "check_session_manifest", "discover_resumable_sessions"]
