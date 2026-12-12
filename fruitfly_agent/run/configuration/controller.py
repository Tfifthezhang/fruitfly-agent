"""Harness-profile discovery and the saved configuration controller."""

from __future__ import annotations

from dataclasses import replace
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from fruitfly_agent.interactive import ConfigurationActionResult, ConfigurationSnapshot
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
from .views import prompt_choices
from .selection import choose_algorithm, toggle
from .snapshot import ModelAccess, configuration_snapshot
from .validation import validate_for_save
from .publication import saved_configuration
from .resolution import HarnessSelection
from .persistence import FileTransaction, write_bytes
from .planning import PreparedConfiguration
from .draft import ConfigurationDraft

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
        models = self._model_access.models_for(current)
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

    @property
    def _model_access(self) -> ModelAccess:
        return ModelAccess(self._path, self.model_setup, self._secret_resolver)

    def snapshot(self) -> ConfigurationSnapshot:
        return configuration_snapshot(self._draft, self._model_access, catalog=self._catalog,
            mechanism_setup=self.mechanism_setup, read_only=self.read_only, artifact_store=self._artifact_store,
            prompt_choices=self._prompt_choices, changed=self.changed)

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
        models = self._model_access.models_for(profile)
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
        candidate, related = toggle(self._catalog, self.profile(), mechanism_id, enabled)
        self._replace_profile(candidate)
        action = "enabled" if enabled else "disabled"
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
        self._assert_editable()
        self._replace_profile(choose_algorithm(self._catalog, self.profile(), group_id, option_id))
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
            connections.update(spec.connection_id for spec in self._model_access.models_for(profile).values()
                               if spec.connection_id is not None)
        return {'connections': tuple(sorted(connections)), 'services': tuple(sorted(self._service_labels()))}

    def _service_labels(self) -> dict[str, str]:
        from .network import service_labels
        workspace = self.model_setup.workspace if self.model_setup is not None else self._path.parent
        return service_labels(self._catalog, self._draft.config.profiles.values(), workspace)

    def network_rows(self):
        from .network import service_rows
        from fruitfly_agent.providers.connections.registry import builtin_connections

        connections = {item.id: item.label for item in builtin_connections().definitions()}
        models = [spec for profile in self._draft.config.profiles.values() for spec in self._model_access.models_for(profile).values()]
        return service_rows(models, connections, self._service_labels())

    def check_network(self, connection: str) -> ConfigurationActionResult:
        import yaml
        from fruitfly_agent.network.diagnostics import check_http
        from fruitfly_agent.network.policy import parse_policy
        from fruitfly_agent.providers.services import service_definition

        profile = self.profile()
        default, routes, _ = parse_policy(yaml.safe_dump(self.network_document()).encode())
        specs = [spec for spec in self._model_access.models_for(profile).values() if spec.connection_id == connection]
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
        return validate_for_save(self._draft.config, self._draft.selected, catalog=self._catalog,
                                 models_for=self._model_access.models_for, path=self._path, artifact_store=self._artifact_store)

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
        models = deepcopy(self._model_access.models_for(profile)) if for_application else {}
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
        return saved_configuration(candidate, published, self._path)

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
