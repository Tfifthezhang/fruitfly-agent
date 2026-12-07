"""Harness-profile discovery and the saved configuration controller."""

from __future__ import annotations

from dataclasses import replace
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from fruitfly_agent.interactive import ConfigurationActionResult, ConfigurationSnapshot
from fruitfly_agent.interactive.contracts.configuration import ConfigurationProblem
from fruitfly_agent.lab.catalog import (
    LabCatalog,
    MechanismSelection,
)
from .profile import (
    HarnessConfig,
    HarnessProfile,
    load_harness_config,
)
from fruitfly_agent.providers.registry import load_model_specs
from fruitfly_agent.run.storage.artifacts import DataArtifactStore
from .views import mechanism_views, prompt_choices
from .validation import inactive_profile_problems
from .resolution import HarnessSelection, model_catalog_path
from .persistence import FileTransaction, write_bytes
from .planning import PreparedConfiguration
from .draft import ConfigurationDraft
from fruitfly_agent.providers.specs import ModelSpec

if TYPE_CHECKING:
    from .model_setup import RunModelSetup
    from .mechanism_setup import RunMechanismSetup


class RunConfigurationController:
    """Edit and save a profile without mutating the active Agent session."""

    def __init__(
        self,
        selection: HarnessSelection,
        catalog: LabCatalog,
        artifact_store: DataArtifactStore | None = None,
        *,
        prompt_choices_provider=None,
        read_only: bool = False,
        secret_resolver=None,
        default_config_path: Path | None = None,
    ) -> None:
        self._original = selection.config
        self.read_only = read_only
        self._secret_resolver = secret_resolver
        self.default_config_path = default_config_path or selection.config_path.parent / "default-config.yaml"
        self._draft = ConfigurationDraft(selection.config, selection.profile.profile_id)
        self._original_selected = selection.profile.profile_id
        self._path = selection.config_path
        self._catalog = catalog
        if artifact_store is None:
            raise ValueError("configuration requires an injected artifact store")
        self._artifact_store = artifact_store
        self._persisted = selection.persisted
        self._prompt_choices = prompt_choices_provider or (lambda profile: prompt_choices(profile))
        self.model_setup: RunModelSetup | None = None
        self.mechanism_setup: RunMechanismSetup | None = None

    @property
    def config_path(self) -> Path:
        return self._path

    def profile(self, profile_id: str | None = None) -> HarnessProfile:
        return self._draft.config.select(profile_id or self._draft.selected)

    def stage_profile(self, profile: HarnessProfile) -> None:
        self._assert_editable()
        self._replace_profile(profile)

    def restore_defaults(self) -> ConfigurationActionResult:
        """Stage default harness settings while preserving daily model/credential drafts."""
        self._assert_editable()
        if not self.default_config_path.is_file():
            raise ValueError(f"default configuration not found: {self.default_config_path}")
        defaults = load_harness_config(self.default_config_path, catalog=self._catalog)
        baseline = defaults.select()
        self._catalog.resolve(baseline.mechanisms)
        from fruitfly_agent.run.storage.prompts import resolve_base_prompt
        resolve_base_prompt(baseline.prompt, self._artifact_store, contents=baseline.artifact_contents)
        for reference in baseline.artifact_bindings.values():
            if reference not in baseline.artifact_contents:
                self._artifact_store.read_text(reference)
        current = self.profile()
        models = self._models(current)
        missing = set(self._catalog.required_model_profiles(baseline.mechanisms)) - models.keys()
        if missing:
            raise ValueError("default mechanisms require model profiles in the daily catalog: " + ", ".join(sorted(missing)))
        self._replace_profile(replace(current, prompt=baseline.prompt, mechanisms=baseline.mechanisms,
            artifact_bindings=baseline.artifact_bindings, execution=baseline.execution,
            artifact_contents=baseline.artifact_contents, component_settings=baseline.component_settings,
            component_documents=tuple(replace(d, reference=d.reference if d.reference.get('default') is True else {})
                                      for d in baseline.component_documents),
            source_files=tuple(source for source in current.source_files if not source.path.startswith('package:'))
                + tuple(source for source in baseline.source_files if source.path.startswith('package:')),
            configured=baseline.configured))
        return _changed("restored default harness settings in the draft; model settings and credentials retained; save, then apply or start a session")

    @property
    def changed(self) -> bool:
        return self._is_changed()

    def _models(self, profile: HarnessProfile):
        return self.model_setup.models(profile) if self.model_setup is not None else load_model_specs(*profile.model_sources(self._path))

    def _model_credential_available(self, spec: ModelSpec) -> bool:
        if spec.access and 'credential' in spec.access:
            from fruitfly_agent.providers.registry import credential_available
            if self.model_setup is not None:
                return credential_available(spec, {**self.model_setup.environment, **self.model_setup.credentials.values})
            name = spec.access['credential']['env']
            value = self._secret_resolver(name) if self._secret_resolver is not None else None
            return credential_available(spec, {name: value} if value else {})
        if spec.access:
            if self.model_setup is not None:
                return self.model_setup.connections.service.ready(spec.access['integration'], spec.access['account'])
            from fruitfly_agent.providers.registry import credential_available
            return credential_available(spec, {})
        return self._secret_resolver is None or bool(self._secret_resolver(spec.provider.api_key_env))

    def snapshot(self) -> ConfigurationSnapshot:
        from fruitfly_agent.run.storage.prompts import resolve_base_prompt
        profile = self._draft.config.select(self._draft.selected)
        warnings: list[str] = []
        problems: list[ConfigurationProblem] = []
        def report(code: str, message: str, *, operations=("start", "apply"), component="", source="") -> None:
            warnings.append(message)
            problems.append(ConfigurationProblem(
                code, profile.profile_id, message, operations, component, source or str(self._path)))

        for source in profile.source_files:
            try:
                source.check()
            except (OSError, ValueError) as exc:
                report("source_changed", str(exc) + "; reload configuration before applying",
                       operations=("save", "start", "apply", "export"), source=source.path)
        try:
            models = self._models(profile)
            selected_model = profile.model_profile
            if selected_model is None and len(models) == 1:
                selected_model = next(iter(models))
            elif selected_model is None:
                report("missing_model", "Select an executor model before starting")
            elif selected_model not in models:
                report("unknown_model", f"unknown model profile {selected_model!r}")
        except (OSError, TypeError, ValueError) as exc:
            models = {}
            selected_model = profile.model_profile
            report("invalid_catalog", str(exc), operations=("save", "start", "apply", "export"),
                   source=str(model_catalog_path(profile, self._path)))
        if self._secret_resolver is not None and selected_model in models:
            name = models[selected_model].provider.api_key_env
            if not self._model_credential_available(models[selected_model]):
                report("model_credential", f"missing model credential: {name}")
        if self.model_setup is not None and selected_model is not None and selected_model in models:
            status = self.model_setup.credential_status(selected_model)
            if status == 'Authorization required':
                report("model_credential", f"Model {selected_model!r} requires account authorization. Open Configure → model → Connections…")
            elif status == 'API key missing':
                report("model_credential", 'missing model credential: ' + models[selected_model].provider.api_key_env)
        if selected_model in models:
            aliases = profile.resolved_model_roles(selected_model)
            for role, alias in aliases.items():
                if alias not in models:
                    report("unknown_role_model", f"Model role {role!r} references unknown alias {alias!r}",
                           operations=("save", "start", "apply", "export"))
        if self.read_only:
            try:
                credential_missing = [name for name in self._catalog.required_credentials(profile.mechanisms)
                           if self._secret_resolver is not None and not self._secret_resolver(name)]
                for name in self._catalog.required_model_profiles(profile.mechanisms):
                    if name not in models:
                        report("runtime_requirement", f"unknown auxiliary model profile {name!r}")
                    elif self._secret_resolver is not None and not self._model_credential_available(models[name]):
                        credential_missing.append(models[name].provider.api_key_env)
                if credential_missing:
                    report("runtime_requirement", "missing credentials: " + ", ".join(credential_missing))
            except (TypeError, ValueError) as exc:
                report("runtime_requirement", str(exc))
        try:
            self._catalog.resolve(profile.mechanisms)
        except (TypeError, ValueError) as exc:
            report("runtime_requirement", str(exc))
        try:
            _, prompt_identity = resolve_base_prompt(profile.prompt, self._artifact_store, contents=profile.artifact_contents)
            prompt_label = prompt_identity["label"]
        except (OSError, TypeError, ValueError) as exc:
            report("invalid_prompt", str(exc), operations=("save", "start", "apply", "export"))
            prompt_label = profile.prompt
        prompt_options, prompt_labels, prompt_groups = self._prompt_choices(profile)
        view_warnings: list[str] = []
        mechanisms, selection_groups = mechanism_views(profile, self._catalog, view_warnings)
        for message in view_warnings:
            report("invalid_component", message, operations=("save", "start", "apply", "export"))
        if self.mechanism_setup is not None:
            projected = []
            for mechanism in mechanisms:
                definition = self._catalog.get(mechanism.mechanism_id)
                if definition.credential_variables is not None:
                    try:
                        status = self.mechanism_setup.credential_status(mechanism.mechanism_id)
                    except (TypeError, ValueError):
                        status = ()  # Existing parameter validation reports the error.
                    mechanism = replace(mechanism, effects=(*mechanism.effects,
                        *(name + (': set' if available else ': missing') for name, available in status)))
                    missing_names = [name for name, available in status if not available]
                    if mechanism.enabled and missing_names:
                        report("runtime_requirement", mechanism.label + ': missing credentials: ' + ', '.join(missing_names))
                if definition.setup is not None:
                    try:
                        missing = self.mechanism_setup.issues(mechanism.mechanism_id)
                    except (TypeError, ValueError):
                        missing = ('valid settings',)
                    mechanism = replace(mechanism, setup_available=True,
                        setup_status='Missing: ' + ', '.join(missing) if missing else 'Ready; credentials set')
                    if mechanism.enabled and missing:
                        message = (f"{mechanism.label}: missing {', '.join(missing)}. "
                                   f"Open Configure → {mechanism.category.capitalize()} → "
                                   f"{mechanism.label} → Set up…")
                        document = next((document for document in profile.component_documents
                                         if document.id == mechanism.mechanism_id), None)
                        report("incomplete_setup", message, component=mechanism.mechanism_id,
                               source=document.source if document else str(self._path))
                projected.append(mechanism)
            mechanisms = tuple(projected)
        problems.extend(ConfigurationProblem("invalid_profile_source", profile_id, message,
            ("save", "start", "apply", "export"), source=str(self._path))
            for profile_id, message in self._draft.config.profile_errors.items())
        problems.extend(inactive_profile_problems(
            self._draft.config, self._draft.selected, self._path, self._catalog, self._models,
            self._model_credential_available, self.mechanism_setup,
        ))
        return ConfigurationSnapshot(
            config_path=str(self._path),
            selected_profile=self._draft.selected,
            profiles=tuple(sorted(self._draft.config.profiles)),
            model_catalog=profile.model_catalog,
            model_profile=selected_model,
            model_profiles=tuple(sorted(models)),
            mechanisms=tuple(mechanisms),
            selection_groups=tuple(selection_groups),
            prompt_reference=profile.prompt,
            prompt_label=prompt_label,
            prompt_options=prompt_options,
            prompt_option_labels=prompt_labels,
            prompt_option_groups=prompt_groups,
            ready=not any("start" in problem.operations and problem.profile == self._draft.selected
                          for problem in problems),
            changed=self._is_changed(),
            warnings=tuple(warnings),
            problems=tuple(problems),
            revision=self._draft.revision,
            source_fingerprints=tuple((source.path, source.digest) for source in profile.source_files),
        )

    def saved_snapshot(self) -> ConfigurationSnapshot | None:
        """Describe the saved configuration without consulting pending forms or secrets."""
        if not self._persisted:
            return None
        selection = HarnessSelection(self._original, self._original.select(self._original_selected),
                                     self._path, True)
        resolver = self.model_setup.environment.get if self.model_setup is not None else self._secret_resolver
        saved = RunConfigurationController(selection, self._catalog, self._artifact_store,
            read_only=True, secret_resolver=resolver)
        return saved.snapshot()

    def select_profile(self, profile_id: str) -> ConfigurationActionResult:
        self._assert_editable()
        self._draft.update(self._draft.config, selected=profile_id)
        return _changed(
            f"staged profile {profile_id!r}; save, then apply or start a session"
        )

    def select_model(self, model_profile: str) -> ConfigurationActionResult:
        profile = self._draft.config.select(self._draft.selected)
        models = self._models(profile)
        if model_profile not in models:
            available = ", ".join(sorted(models)) or "none"
            raise ValueError(
                f"unknown model profile {model_profile!r} (available: {available})"
            )
        self._replace_profile(replace(profile, model_profile=model_profile))
        return _changed(
            f"staged model {model_profile!r}; save, then apply or start a session"
        )

    def select_prompt(self, reference: str) -> ConfigurationActionResult:
        from fruitfly_agent.run.storage.prompts import resolve_base_prompt
        resolve_base_prompt(reference, self._artifact_store)
        profile = self._draft.config.select(self._draft.selected)
        self._replace_profile(replace(profile, prompt=reference))
        return _changed(f"staged base prompt {reference!r}; save, then apply or start a session")

    def bind_target(self, kind: str, key: str, reference: str):
        """Persist a declared host binding; target-specific validation lives in Lab."""
        if kind == "prompt":
            return self.select_prompt(reference)
        if kind == 'configuration':
            from fruitfly_agent.runtime_spec import apply_profile_binding
            profile = self._draft.config.select(self._draft.selected)
            self._replace_profile(apply_profile_binding(profile, kind, key, self._artifact_store.read_text(reference)))
            return _changed('staged execution configuration; save before applying settings')
        if kind != "artifact":
            raise ValueError("unsupported target binding kind")
        profile = self._draft.config.select(self._draft.selected)
        slots = self._catalog.artifact_slots(profile.mechanisms)
        if key not in slots:
            raise ValueError("target slot is not enabled")
        self._artifact_store.read_text(reference)
        bindings = dict(profile.artifact_bindings)
        bindings[key] = reference
        self._replace_profile(replace(profile, artifact_bindings=bindings))
        return _changed("staged target artifact; save before applying settings")

    def preview_prompt(self, reference: str) -> tuple[str, str, str]:
        from fruitfly_agent.run.storage.prompts import resolve_base_prompt
        content, identity = resolve_base_prompt(reference, self._artifact_store, contents=self.profile().artifact_contents)
        return dict(self._prompt_choices(self.profile())[1]).get(reference, identity["label"]), identity["content_hash"], content

    def select_model_catalog(self, path: str) -> ConfigurationActionResult:
        value = path.strip()
        if not value:
            raise ValueError("model catalog path must not be empty")
        profile = self._draft.config.select(self._draft.selected)
        self._assert_editable()
        roles = {role: binding for role, binding in profile.model_roles.items() if role != "executor"}
        candidate = replace(profile, model_catalog=value, model_profile=None, model_roles=roles)
        models = load_model_specs(*candidate.model_sources(self._path))
        selected = next(iter(models)) if len(models) == 1 else None
        profiles = {
            key: replace(item, model_catalog=value) if key != self._draft.selected
            else replace(candidate, model_profile=selected)
            for key, item in self._draft.config.profiles.items()
        }
        self._draft.update(replace(self._draft.config, profiles=profiles))
        suffix = f" and selected {selected!r}" if selected is not None else ""
        return _changed(
            f"staged model catalog {value!r}{suffix}; "
            "save, then apply or start a session"
        )

    def set_mechanism(
        self,
        mechanism_id: str,
        *,
        enabled: bool,
    ) -> ConfigurationActionResult:
        definition = self._catalog.get(mechanism_id)
        profile = self._draft.config.select(self._draft.selected)
        selections = {
            item.mechanism_id: item for item in profile.mechanisms
        }
        changed_ids = {mechanism_id}
        if enabled:
            descriptor = definition.descriptor
            disabled = set(descriptor.conflicts)
            disabled.update(
                item.mechanism_id
                for item in self._catalog.descriptors()
                if mechanism_id in item.conflicts
            )
            if descriptor.exclusive_group is not None:
                disabled.update(
                    item.mechanism_id
                    for item in self._catalog.descriptors()
                    if item.exclusive_group == descriptor.exclusive_group
                    and item.mechanism_id != mechanism_id
                )
            for other_id in disabled:
                if other_id in selections:
                    selections[other_id] = replace(
                        selections[other_id],
                        enabled=False,
                    )
                    changed_ids.add(other_id)
            pending = list(self._catalog.capability_dependencies(mechanism_id, selections.values()))
            visited: set[str] = set()
            while pending:
                required_id = pending.pop()
                if required_id in visited:
                    continue
                visited.add(required_id)
                required = self._catalog.get(required_id).descriptor
                existing = selections.get(required_id)
                selections[required_id] = MechanismSelection(
                    required_id,
                    enabled=True,
                    parameters=(
                        existing.parameters
                        if existing is not None
                        else {item.name: item.default for item in required.parameters}
                    ),
                )
                changed_ids.add(required_id)
                pending.extend(self._catalog.capability_dependencies(required_id, selections.values()))
        else:
            dependency_map = {
                item.mechanism_id: self._catalog.capability_dependencies(item.mechanism_id, selections.values())
                for item in self._catalog.descriptors()
                if selections.get(item.mechanism_id, MechanismSelection(item.mechanism_id, False)).enabled
            }
            pending = [mechanism_id]
            visited = set()
            while pending:
                disabled_id = pending.pop()
                if disabled_id in visited:
                    continue
                visited.add(disabled_id)
                existing = selections.get(disabled_id)
                if existing is not None:
                    selections[disabled_id] = replace(existing, enabled=False)
                changed_ids.add(disabled_id)
                pending.extend(
                    item.mechanism_id
                    for item in self._catalog.descriptors()
                    if disabled_id in dependency_map.get(item.mechanism_id, ())
                    and selections.get(
                        item.mechanism_id,
                        MechanismSelection(item.mechanism_id, False),
                    ).enabled
                )
        existing = selections.get(mechanism_id)
        selections[mechanism_id] = MechanismSelection(
            mechanism_id,
            enabled=enabled,
            parameters=(
                existing.parameters
                if existing is not None
                else {
                    item.name: item.default
                    for item in definition.descriptor.parameters
                }
            ),
        )
        self._replace_profile(
            replace(profile, mechanisms=tuple(selections.values()))
        )
        action = "enabled" if enabled else "disabled"
        related = sorted(changed_ids - {mechanism_id})
        suffix = (
            f"; adjusted dependencies/conflicts: {', '.join(related)}"
            if related
            else ""
        )
        return _changed(
            f"staged {mechanism_id!r} {action}{suffix}; "
            "save, then apply or start a session"
        )

    def select_algorithm(self, group_id: str, option_id: str | None) -> ConfigurationActionResult:
        """Apply one declared algorithm choice to the draft as an atomic operation."""
        members = [definition for definition in self._catalog.definitions()
                   if definition.selection_group == group_id]
        if not members:
            raise ValueError(f"unknown algorithm selection group {group_id!r}")
        member_ids = {item.descriptor.mechanism_id for item in members}
        if option_id is not None and option_id not in member_ids:
            raise ValueError(f"option {option_id!r} is not in selection group {group_id!r}")
        if option_id is None and not members[0].selection_group_allow_disabled:
            raise ValueError(f"selection group {group_id!r} cannot be disabled")
        profile = self._draft.config.select(self._draft.selected)
        original_draft = self._draft.config
        try:
            selected = {item.mechanism_id: item for item in profile.mechanisms}
            if option_id is None:
                for mechanism_id in member_ids:
                    if selected.get(mechanism_id, MechanismSelection(mechanism_id, False)).enabled:
                        self.set_mechanism(mechanism_id, enabled=False)
            else:
                # Disable sibling choices in the candidate draft, then let the
                # ordinary mechanism controller install dependencies/conflicts.
                for mechanism_id in member_ids - {option_id}:
                    existing = selected.get(mechanism_id)
                    if existing is not None:
                        selected[mechanism_id] = replace(existing, enabled=False)
                self._replace_profile(replace(profile, mechanisms=tuple(selected.values())))
                self.set_mechanism(option_id, enabled=True)
            candidate = self._draft.config.select(self._draft.selected)
            self._catalog.resolve(candidate.mechanisms)
        except BaseException:
            self._draft.update(original_draft)
            raise
        return _changed(f"staged selection {option_id or 'disabled'} in {group_id}; save, then apply or start a session")

    def set_parameter(
        self,
        mechanism_id: str,
        name: str,
        value: str,
    ) -> ConfigurationActionResult:
        definition = self._catalog.get(mechanism_id)
        descriptors = {
            item.name: item for item in definition.descriptor.parameters
        }
        try:
            parameter = descriptors[name]
        except KeyError as exc:
            available = ", ".join(sorted(descriptors)) or "none"
            raise ValueError(
                f"unknown parameter {name!r} for {mechanism_id!r} "
                f"(available: {available})"
            ) from exc
        parsed = parameter.parse(value)
        profile = self._draft.config.select(self._draft.selected)
        selections = list(profile.mechanisms)
        index = next((i for i, item in enumerate(selections)
                      if item.mechanism_id == mechanism_id), len(selections))
        existing = selections[index] if index < len(selections) else None
        parameters = (dict(existing.parameters) if existing is not None else
                      {item.name: item.default for item in definition.descriptor.parameters})
        parameters[name] = parsed
        selection = MechanismSelection(
            mechanism_id, enabled=existing.enabled if existing is not None else False,
            parameters=parameters,
        )
        if existing is None:
            selections.append(selection)
        else:
            selections[index] = selection
        self._replace_profile(replace(profile, mechanisms=tuple(selections)))
        return _changed(
            f"staged {mechanism_id}.{name}={parsed!r}; "
            "save, then apply or start a session"
        )

    def network_document(self) -> dict:
        from .network import network_document
        return network_document(self._path, self.profile())

    def network_targets(self) -> dict[str, tuple[str, ...]]:
        from fruitfly_agent.providers.connections.registry import builtin_connections
        connections = {item.id for item in builtin_connections().definitions()}
        for profile in self._draft.config.profiles.values():
            connections.update(spec.connection_id for spec in self._models(profile).values()
                               if spec.connection_id is not None)
        services: set[str] = set()
        workspace = self.model_setup.workspace if self.model_setup is not None else self._path.parent
        for definition in self._catalog.definitions():
            discover = definition.network_services
            if discover is None:
                continue
            for profile in self._draft.config.profiles.values():
                identifier = definition.descriptor.mechanism_id
                values = next((item.parameters for item in profile.mechanisms
                               if item.mechanism_id == identifier), {})
                services.update(discover(definition.descriptor.normalize_parameters(values), workspace))
        return {'connections': tuple(sorted(connections)), 'services': tuple(sorted(services))}

    def network_rows(self):
        from .network import service_rows
        from fruitfly_agent.providers.connections.registry import builtin_connections

        connections = {item.id: item.label for item in builtin_connections().definitions()}
        models = [spec for profile in self._draft.config.profiles.values() for spec in self._models(profile).values()]
        labels = {}
        workspace = self.model_setup.workspace if self.model_setup is not None else self._path.parent
        for definition in self._catalog.definitions():
            if definition.network_services is None:
                continue
            for profile in self._draft.config.profiles.values():
                values = next((item.parameters for item in profile.mechanisms
                               if item.mechanism_id == definition.descriptor.mechanism_id), {})
                for key in definition.network_services(definition.descriptor.normalize_parameters(values), workspace):
                    label = definition.descriptor.label
                    labels[key] = label + (' · ' + key.split('.', 1)[1] if '.' in key else '')
        return service_rows(models, connections, labels)

    def check_network(self, connection: str) -> ConfigurationActionResult:
        import yaml
        from fruitfly_agent.network.diagnostics import check_http
        from fruitfly_agent.network.policy import parse_policy
        from fruitfly_agent.providers.services import service_definition

        profile = self.profile()
        default, routes, _ = parse_policy(yaml.safe_dump(self.network_document()).encode())
        specs = [spec for spec in self._models(profile).values() if spec.connection_id == connection]
        if specs:
            spec = specs[0]
            endpoint = spec.provider.base_url or service_definition(spec.service, spec.provider.protocol).base_url
            fallback = (spec.access or {}).get('integration', '')
        else:
            from fruitfly_agent.providers.connections.registry import builtin_connections
            endpoint = builtin_connections().get(connection).endpoint
            fallback = connection
        if not endpoint:
            raise ValueError('Connection has no explicit diagnostic endpoint')
        route = routes.get(connection, routes.get(fallback, default))
        environment = None if self.model_setup is None else {
            **self.model_setup.environment, **self.model_setup.credentials.values}
        result = check_http(route, endpoint, environment)
        return ConfigurationActionResult(f'{connection} · {result.mode} · {result.result} · {result.seconds:.2f}s')

    def stage_network(self, document: dict, secrets: Mapping[str, str] | None = None) -> ConfigurationActionResult:
        import yaml
        from fruitfly_agent.network.policy import parse_policy
        from .network import network_path

        self._assert_editable()
        content = yaml.safe_dump(document, sort_keys=False).encode('utf-8')
        parse_policy(content)
        profile = self.profile()
        reference = profile.network_file or 'network.yaml'
        target = network_path(self._path, reference)
        if not target.is_relative_to(self._path.resolve().parent) or target == self._path.resolve():
            raise ValueError('Network policy must be a separate file inside the configuration directory')
        if target == self._path.with_name('secrets.env').resolve():
            raise ValueError('Network policy cannot overwrite the secret file')
        if any(target in item.model_sources(self._path) for item in self._draft.config.profiles.values()):
            raise ValueError('Network policy cannot overwrite a model catalog')
        if profile.network_file is None and target.exists():
            raise ValueError('Reference the existing network.yaml before editing')
        if secrets:
            if self.model_setup is None:
                raise ValueError('Secret staging is unavailable in this configuration')
            variables = {proxy[field] for proxy in document.get('proxies', {}).values()
                         for field in ('username_env', 'password_env') if field in proxy}
            if secrets.keys() - variables:
                raise ValueError('Each staged proxy credential must have a policy reference')
            for name, value in secrets.items():
                self.model_setup.credentials.check(name, value)
            self.model_setup.credentials.values.update({name: value for name, value in secrets.items() if value})
        profiles = {key: replace(item, network_file=reference, network_content=content)
                    for key, item in self._draft.config.profiles.items()}
        self._draft.update(replace(self._draft.config, profiles=profiles))
        return _changed('Network settings staged')

    def _validated_config(self) -> HarnessConfig:
        self._assert_editable()
        from fruitfly_agent.run.storage.prompts import resolve_base_prompt
        if self._draft.config.profile_errors:
            raise ValueError("Repair and reload unavailable profiles before saving: "
                             + ", ".join(sorted(self._draft.config.profile_errors)))
        candidate = replace(self._draft.config, default_profile=self._draft.selected)
        for profile in candidate.profiles.values():
            for source in profile.source_files:
                source.check()
            self._catalog.resolve(profile.mechanisms)
            bindings = {value for role, value in profile.model_roles.items()
                        if role != "executor" and isinstance(value, str)}
            if profile.model_profile is not None:
                bindings.add(profile.model_profile)
            if bindings or any(path.exists() for path in profile.model_sources(self._path)):
                models = self._models(profile)
                missing = bindings - models.keys()
                if missing:
                    raise ValueError(
                        f"Select a valid model before saving (profile {profile.profile_id!r}): "
                        + ", ".join(sorted(missing))
                    )
            resolve_base_prompt(profile.prompt, self._artifact_store, contents=profile.artifact_contents)
        return candidate

    def review_changes(self) -> tuple[str, ...]:
        """Describe draft changes without exposing setting or credential values."""
        rows = []
        if self._draft.selected != self._original_selected:
            rows.append(f"Selected profile: {self._draft.selected}")
        for name, profile in self._draft.config.profiles.items():
            original = self._original.profiles.get(name)
            if original is None:
                rows.append(f"New profile: {name}")
            elif original != profile:
                rows.append(f"Updated profile: {name}")
                if original.model_profile != profile.model_profile:
                    rows.append(f"Executor: {profile.model_profile or 'Unselected'}")
                previous = {item.mechanism_id: item for item in original.mechanisms}
                for item in profile.mechanisms:
                    if previous.pop(item.mechanism_id, None) != item:
                        rows.append(f"Updated component: {item.mechanism_id}")
                rows.extend(f"Removed component: {identifier}" for identifier in previous)
        if self.model_setup is not None and self.model_setup.changed:
            rows.append("Model or credential changes staged")
        if not self._persisted:
            rows.append("Create system configuration")
        if rows:
            try:
                prepared = self._prepare_commit({})
            except (OSError, TypeError, ValueError) as exc:
                rows.append(f"Save blocked: {exc}")
            else:
                rows.extend(f"Write: {path}" for path in prepared.destinations)
        return tuple(rows)

    def prepare_application(self, environment: Mapping[str, str]) -> PreparedConfiguration:
        blockers = [problem.message for problem in self.snapshot().blockers("apply")
                    if problem.code == "incomplete_setup"]
        if blockers:
            raise ValueError("Cannot apply configuration: " + "; ".join(blockers))
        return self._prepare_commit(environment, for_application=True)

    def _prepare_commit(self, environment: Mapping[str, str], *, for_application: bool = False) -> PreparedConfiguration:
        """Freeze a draft for assembly; only activation may publish its files."""
        from copy import deepcopy
        validated = deepcopy(self._validated_config())
        candidate = validated
        setup = self.model_setup
        model_payloads = setup.payloads() if setup is not None and setup.changed else {}
        secrets = dict(setup.credentials.values) if setup is not None else {}
        from .component_files import prepare_component_files
        candidate, components = prepare_component_files(self._path, candidate, self._catalog, self._artifact_store.read_text)
        if model_payloads.keys() & components.keys():
            raise ValueError("Component output conflicts with a model or credential file")
        payloads = {**model_payloads, **{path: data.decode('utf-8') for path, data in components.items()}}
        profile = candidate.select()
        from .network import network_payload
        network = network_payload(self._path, profile)
        if network.keys() & payloads.keys():
            raise ValueError('Network policy conflicts with another configuration document')
        payloads = {**payloads, **network}
        models = deepcopy(self._models(profile)) if for_application else {}
        sources = tuple(source for item in candidate.profiles.values() for source in item.source_files)
        model_paths = tuple(path for item in candidate.profiles.values() for path in item.model_sources(self._path))
        if self._path in payloads or (components.keys() | network.keys()) & set(model_paths):
            raise ValueError("Configuration documents have conflicting write destinations")
        files = FileTransaction.capture((*payloads, self._path, *model_paths,
            *(Path(source.path) for source in sources if not source.path.startswith('package:'))))
        revision = self._draft.revision
        original_draft = deepcopy(self._draft.config)
        selected = self._draft.selected

        def commit(activate):
            for source in sources:
                source.check()
            if self._draft.revision != revision or self._draft.config != original_draft:
                raise ValueError("Configuration draft changed while preparing; retry")
            if setup is not None:
                current_payloads = setup.payloads() if setup.changed else {}
                if current_payloads != model_payloads or setup.credentials.values != secrets:
                    raise ValueError("Model or credential draft changed while preparing; retry")
            with files.writing((*payloads, self._path)):
                for path, text in payloads.items():
                    write_bytes(path, text.encode('utf-8'))
                from fruitfly_agent.runtime_spec.profiles import save_harness_config as save_prepared
                save_prepared(self._path, candidate)
                accepted = self._saved_configuration(
                    candidate if for_application else validated, candidate)
                activate()
            if setup is not None:
                setup.environment.update(secrets)
                setup.reset()
            self._draft.update(accepted)
            self._original = accepted
            self._original_selected = selected
            self._persisted = True

        return PreparedConfiguration(HarnessSelection(candidate, profile, self._path, True),
            models, {**environment, **secrets}, commit, (*payloads, self._path))

    def save(self) -> ConfigurationActionResult:
        self._prepare_commit({}).commit(lambda: None)
        return ConfigurationActionResult(
            message=(
                f"saved {self._path}; apply settings or use them on a later start or recovery"
            ),
            saved=True,
        )

    def _saved_configuration(self, candidate: HarnessConfig, published: HarnessConfig) -> HarnessConfig:
        import hashlib
        from fruitfly_agent.runtime_spec.documents import DocumentSource
        profiles = {}
        for key, profile in candidate.profiles.items():
            sources = {}
            published_profile = published.profiles[key]
            paths = [self._path]
            paths.extend(Path(document.source) for document in published_profile.component_documents
                         if document.source and "file" in document.reference)
            paths.extend(path for path in published_profile.model_sources(self._path) if path.is_file())
            if profile.network_file is not None:
                from .network import network_path
                paths.append(network_path(self._path, profile.network_file))
            for path in dict.fromkeys(paths):
                sources[str(path)] = DocumentSource(str(path), hashlib.sha256(path.read_bytes()).hexdigest())
            sources.update((source.path, source) for source in profile.source_files if source.path.startswith('package:'))
            profiles[key] = replace(profile, network_content=None, source_files=tuple(sources.values()))
        return replace(candidate, profiles=profiles)

    def reset(self) -> ConfigurationActionResult:
        if self.model_setup is not None:
            self.model_setup.reset()
        self._draft.update(self._original, selected=self._original_selected)
        return ConfigurationActionResult(
            "discarded staged changes; current session was unchanged"
        )

    def _replace_profile(self, profile: HarnessProfile) -> None:
        self._assert_editable()
        profiles = dict(self._draft.config.profiles)
        profiles[profile.profile_id] = profile
        self._draft.update(replace(self._draft.config, profiles=profiles))

    def _assert_editable(self) -> None:
        if self.read_only:
            raise ValueError(f"default configuration is read-only in interaction; edit {self._path} manually")

    def _is_changed(self) -> bool:
        return (
            not self._persisted
            or self._draft.config != self._original
            or self._draft.selected != self._original_selected
            or (self.model_setup is not None and self.model_setup.changed)
        )


def _changed(message: str) -> ConfigurationActionResult:
    return ConfigurationActionResult(message, changed=True)


__all__ = [
    "RunConfigurationController",
]
