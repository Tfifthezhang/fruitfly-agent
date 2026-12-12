"""Evaluate configuration readiness for profiles outside the current operation."""

from dataclasses import replace

from fruitfly_agent.interactive.contracts.configuration import ConfigurationProblem


def inactive_profile_problems(config, selected, path, catalog, models_for, credential_available,
                              mechanism_setup):
    problems = []
    runtime = ("start", "apply")
    publication = ("save", "start", "apply", "export")
    for profile in config.profiles.values():
        if profile.profile_id == selected:
            continue
        try:
            models = models_for(profile)
            executor = profile.model_profile
            if executor is None and len(models) != 1:
                problems.append(ConfigurationProblem("missing_model", profile.profile_id,
                    "Select an executor model before starting", runtime, source=str(path)))
            elif executor is not None and executor not in models:
                problems.append(ConfigurationProblem("unknown_model", profile.profile_id,
                    f"Unknown executor model {executor!r}", publication, source=str(path)))
            elif not credential_available(models[executor or next(iter(models))]):
                problems.append(ConfigurationProblem("model_credential", profile.profile_id,
                    "Executor credentials are required", runtime, source=str(path)))
        except (OSError, TypeError, ValueError) as exc:
            problems.append(ConfigurationProblem("invalid_catalog", profile.profile_id,
                str(exc), runtime, source=str(path)))
        if mechanism_setup is None:
            continue
        documents = {document.id: document for document in profile.component_documents}
        for selection in profile.mechanisms:
            definition = catalog.get(selection.mechanism_id)
            if not selection.enabled or definition.setup is None:
                continue
            try:
                missing = mechanism_setup.issues(selection.mechanism_id, profile=profile)
            except (TypeError, ValueError) as exc:
                problems.append(ConfigurationProblem("invalid_component", profile.profile_id,
                    str(exc), publication, selection.mechanism_id, str(path)))
                continue
            if missing:
                document = documents.get(selection.mechanism_id)
                problems.append(ConfigurationProblem("incomplete_setup", profile.profile_id,
                    f"{definition.descriptor.label}: missing {', '.join(missing)}", runtime,
                    selection.mechanism_id, document.source if document else str(path)))
    return tuple(problems)


def validate_for_save(config, selected, *, catalog, models_for, path, artifact_store):
    from fruitfly_agent.run.storage.prompts import resolve_base_prompt
    if config.profile_errors:
        raise ValueError("Repair and reload unavailable profiles before saving: "
                         + ", ".join(sorted(config.profile_errors)))
    candidate = replace(config, default_profile=selected)
    for profile in candidate.profiles.values():
        for source in profile.source_files:
            source.check()
        catalog.resolve(profile.mechanisms)
        bindings = {value for role, value in profile.model_roles.items()
                    if role != "executor" and isinstance(value, str)}
        if profile.model_profile is not None:
            bindings.add(profile.model_profile)
        if bindings or any(path.exists() for path in profile.model_sources(path)):
            models = models_for(profile)
            missing = bindings - models.keys()
            if missing:
                raise ValueError(
                    f"Select a valid model before saving (profile {profile.profile_id!r}): "
                    + ", ".join(sorted(missing))
                )
        resolve_base_prompt(profile.prompt, artifact_store, contents=profile.artifact_contents)
    return candidate
