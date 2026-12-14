"""Project configuration readiness without changing the draft."""
from __future__ import annotations
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from fruitfly_agent.providers.registry import load_model_specs
from fruitfly_agent.providers.specs import ModelSpec
from .profile import HarnessProfile

from fruitfly_agent.interactive import ConfigurationSnapshot
from fruitfly_agent.interactive.contracts.configuration import ConfigurationProblem
from .views import mechanism_views
from .resolution import model_catalog_path
from .validation import inactive_profile_problems

if TYPE_CHECKING:
    from .model_setup import RunModelSetup


@dataclass(frozen=True)
class ModelAccess:
    path: Path
    model_setup: RunModelSetup | None
    secret_resolver: Callable[[str], str | None] | None

    def models_for(self, profile: HarnessProfile):
        return self.model_setup.models(profile) if self.model_setup is not None else load_model_specs(*profile.model_sources(self.path))

    def available(self, spec: ModelSpec) -> bool:
        if spec.access and 'credential' in spec.access:
            from fruitfly_agent.providers.registry import credential_available
            if self.model_setup is not None:
                return credential_available(spec, {**self.model_setup.environment, **self.model_setup.credentials.values})
            name = spec.access['credential']['env']
            value = self.secret_resolver(name) if self.secret_resolver is not None else None
            return credential_available(spec, {name: value} if value else {})
        if spec.access:
            if self.model_setup is not None:
                return self.model_setup.connections.service.ready(spec.access['integration'], spec.access['account'])
            from fruitfly_agent.providers.registry import credential_available
            return credential_available(spec, {})
        return self.secret_resolver is None or bool(self.secret_resolver(spec.provider.api_key_env))


def configuration_snapshot(draft, access: ModelAccess, *, catalog, mechanism_setup, read_only,
                           artifact_store, prompt_choices, changed: bool) -> ConfigurationSnapshot:
    config, selected, revision = draft.config, draft.selected, draft.revision
    path, model_setup, secret_resolver = access.path, access.model_setup, access.secret_resolver
    models_for, credential_available = access.models_for, access.available
    from fruitfly_agent.run.storage.prompts import resolve_base_prompt
    profile = config.select(selected)
    warnings: list[str] = []
    problems: list[ConfigurationProblem] = []
    def report(code: str, message: str, *, operations=("start", "apply"), component="", source="") -> None:
        warnings.append(message)
        problems.append(ConfigurationProblem(
            code, profile.profile_id, message, operations, component, source or str(path)))

    for source in profile.source_files:
        try:
            source.check()
        except (OSError, ValueError) as exc:
            report("source_changed", str(exc) + "; reload configuration before applying",
                   operations=("save", "start", "apply", "export"), source=source.path)
    try:
        models = models_for(profile)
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
               source=str(model_catalog_path(profile, path)))
    if secret_resolver is not None and selected_model in models:
        name = models[selected_model].provider.api_key_env
        if not credential_available(models[selected_model]):
            report("model_credential", f"missing model credential: {name}")
    if model_setup is not None and selected_model is not None and selected_model in models:
        status = model_setup.credential_status(selected_model)
        if status == 'Authorization required':
            report("model_credential", f"Model {selected_model!r} requires account authorization. Open Configure → model → Connections…")
        elif status == 'API key missing':
            report("model_credential", 'missing model credential: ' + models[selected_model].provider.api_key_env)
    if selected_model is not None and selected_model in models:
        aliases = profile.resolved_model_roles(selected_model)
        for role, alias in aliases.items():
            if alias not in models:
                report("unknown_role_model", f"Model role {role!r} references unknown alias {alias!r}",
                       operations=("save", "start", "apply", "export"))
    if read_only:
        try:
            credential_missing = [name for name in catalog.required_credentials(profile.mechanisms)
                       if secret_resolver is not None and not secret_resolver(name)]
            for name in catalog.required_model_profiles(profile.mechanisms):
                if name not in models:
                    report("runtime_requirement", f"unknown auxiliary model profile {name!r}")
                elif secret_resolver is not None and not credential_available(models[name]):
                    credential_missing.append(models[name].provider.api_key_env)
            if credential_missing:
                report("runtime_requirement", "missing credentials: " + ", ".join(credential_missing))
        except (TypeError, ValueError) as exc:
            report("runtime_requirement", str(exc))
    try:
        catalog.resolve(profile.mechanisms)
    except (TypeError, ValueError) as exc:
        report("runtime_requirement", str(exc))
    try:
        _, prompt_identity = resolve_base_prompt(profile.prompt, artifact_store, contents=profile.artifact_contents)
        prompt_label = prompt_identity["label"]
    except (OSError, TypeError, ValueError) as exc:
        report("invalid_prompt", str(exc), operations=("save", "start", "apply", "export"))
        prompt_label = profile.prompt
    prompt_options, prompt_labels, prompt_groups = prompt_choices(profile)
    view_warnings: list[str] = []
    mechanisms, selection_groups = mechanism_views(profile, catalog, view_warnings)
    for message in view_warnings:
        report("invalid_component", message, operations=("save", "start", "apply", "export"))
    if mechanism_setup is not None:
        projected = []
        for mechanism in mechanisms:
            definition = catalog.get(mechanism.mechanism_id)
            if definition.credential_variables is not None:
                try:
                    credential_statuses = mechanism_setup.credential_status(mechanism.mechanism_id)
                except (TypeError, ValueError):
                    credential_statuses = ()  # Existing parameter validation reports the error.
                mechanism = replace(mechanism, effects=(*mechanism.effects,
                    *(name + (': set' if available else ': missing') for name, available in credential_statuses)))
                missing_names = [name for name, available in credential_statuses if not available]
                if mechanism.enabled and missing_names:
                    report("runtime_requirement", mechanism.label + ': missing credentials: ' + ', '.join(missing_names))
            if definition.setup is not None:
                try:
                    missing = mechanism_setup.issues(mechanism.mechanism_id)
                except (TypeError, ValueError):
                    missing = ('valid settings',)
                mechanism = replace(mechanism, setup_available=True,
                    setup_status='Missing: ' + ', '.join(missing) if missing else 'Ready; credentials set')
                if mechanism.enabled and missing:
                    message = (f"{mechanism.label}: missing {', '.join(missing)}. "
                               f"Open Configure → {mechanism.feature_path[0][1] if mechanism.feature_path else mechanism.category.capitalize()} → "
                               f"{mechanism.label} → Set up…")
                    document = next((document for document in profile.component_documents
                                     if document.id == mechanism.mechanism_id), None)
                    report("incomplete_setup", message, component=mechanism.mechanism_id,
                           source=document.source if document else str(path))
            projected.append(mechanism)
        mechanisms = tuple(projected)
    problems.extend(ConfigurationProblem("invalid_profile_source", profile_id, message,
        ("save", "start", "apply", "export"), source=str(path))
        for profile_id, message in config.profile_errors.items())
    problems.extend(inactive_profile_problems(
        config, selected, path, catalog, models_for,
        credential_available, mechanism_setup,
    ))
    return ConfigurationSnapshot(
        config_path=str(path),
        selected_profile=selected,
        profiles=tuple(sorted(config.profiles)),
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
        ready=not any("start" in problem.operations and problem.profile == selected
                      for problem in problems),
        changed=changed,
        warnings=tuple(warnings),
        problems=tuple(problems),
        revision=revision,
        source_fingerprints=tuple((source.path, source.digest) for source in profile.source_files),
    )
