"""Resolve one mechanism or group choice before updating the configuration draft."""
from dataclasses import replace
from fruitfly_agent.lab.catalog import LabCatalog, MechanismSelection
from .profile import HarnessProfile


def toggle(catalog: LabCatalog, profile: HarnessProfile, mechanism_id: str, enabled: bool) -> tuple[HarnessProfile, list[str]]:
    definition = catalog.get(mechanism_id)
    selections = {item.mechanism_id: item for item in profile.mechanisms}
    changed_ids = {mechanism_id}

    def selection(key: str, active: bool) -> MechanismSelection:
        current = selections.get(key)
        parameters = current.parameters if current is not None else {
            item.name: item.default for item in catalog.get(key).descriptor.parameters}
        return MechanismSelection(key, enabled=active, parameters=parameters)

    if enabled:
        descriptor = definition.descriptor
        disabled = set(descriptor.conflicts)
        disabled.update(
            item.mechanism_id
            for item in catalog.descriptors()
            if mechanism_id in item.conflicts
        )
        if descriptor.exclusive_group is not None:
            disabled.update(
                item.mechanism_id
                for item in catalog.descriptors()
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
        pending = list(catalog.capability_dependencies(mechanism_id, selections.values()))
        visited: set[str] = set()
        while pending:
            required_id = pending.pop()
            if required_id in visited:
                continue
            visited.add(required_id)
            selections[required_id] = selection(required_id, True)
            changed_ids.add(required_id)
            pending.extend(catalog.capability_dependencies(required_id, selections.values()))
    else:
        dependents: dict[str, list[str]] = {}
        for entry in selections.values():
            if entry.enabled:
                for dependency in catalog.capability_dependencies(entry.mechanism_id, selections.values()):
                    dependents.setdefault(dependency, []).append(entry.mechanism_id)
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
            pending.extend(dependents.get(disabled_id, ()))

    selections[mechanism_id] = selection(mechanism_id, enabled)
    return replace(profile, mechanisms=tuple(selections.values())), sorted(changed_ids - {mechanism_id})


def choose_algorithm(catalog: LabCatalog, profile: HarnessProfile, group_id: str, option_id: str | None) -> HarnessProfile:
    members = [definition for definition in catalog.definitions()
               if definition.selection_group == group_id]
    if not members:
        raise ValueError(f"unknown algorithm selection group {group_id!r}")
    member_ids = {item.descriptor.mechanism_id for item in members}
    if option_id is not None and option_id not in member_ids:
        raise ValueError(f"option {option_id!r} is not in selection group {group_id!r}")
    if option_id is None and not members[0].selection_group_allow_disabled:
        raise ValueError(f"selection group {group_id!r} cannot be disabled")
    if option_id is None:
        for item in profile.mechanisms:
            if item.mechanism_id in member_ids and item.enabled:
                profile, _ = toggle(catalog, profile, item.mechanism_id, False)
    else:
        siblings = member_ids - {option_id}
        profile = replace(profile, mechanisms=tuple(
            replace(item, enabled=False) if item.mechanism_id in siblings else item
            for item in profile.mechanisms))
        profile, _ = toggle(catalog, profile, option_id, True)
    catalog.resolve(profile.mechanisms)
    return profile
