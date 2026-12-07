"""One strict component configuration shared by frontends and Python callers."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Mapping

import yaml

from .model_roles import ModelRoleBinding, normalize_model_roles, resolve_model_roles
from .selections import MechanismSelection
from .execution import validate_execution
from .components import ComponentConfiguration
from .documents import DocumentReader, mapping
DEFAULT_PROMPT_ID = "assistant-default"


DEFAULT_HARNESS_CONFIG_NAME = ".fruitfly/config.yaml"

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


@dataclass(frozen=True)
class HarnessProfile:
    profile_id: str
    model_catalog: str = "models.yaml"
    model_profile: str | None = None
    mechanisms: tuple[MechanismSelection, ...] = ()
    prompt: str = DEFAULT_PROMPT_ID
    artifact_bindings: Mapping[str, str] = field(default_factory=dict)
    execution: Mapping[str, Any] = field(default_factory=dict)
    component_documents: tuple[ComponentConfiguration, ...] = ()
    model_roles: Mapping[str, ModelRoleBinding] = field(default_factory=dict)
    source_files: tuple = field(default=(), compare=False, repr=False)
    artifact_contents: Mapping[str, str] = field(default_factory=dict, repr=False)
    configured: bool = field(default=False, compare=False, repr=False)
    component_settings: Mapping[str, Any] = field(default_factory=dict)
    extensions: tuple[str, ...] = ()
    subscription_catalog: str | None = None
    network_file: str | None = None
    network_content: bytes | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.network_file is not None and (not isinstance(self.network_file, str) or not self.network_file.strip()):
            raise ValueError('network.file must be a nonempty path')
        if self.network_content is not None and (self.network_file is None or not isinstance(self.network_content, bytes)):
            raise ValueError('A prepared network document requires a file reference and bytes')
        if isinstance(self.extensions, str) or any(not isinstance(v, str) or not v.strip() for v in self.extensions):
            raise ValueError('extensions must be explicit nonempty source strings')
        object.__setattr__(self, 'extensions', tuple(self.extensions))
        if len(set(self.extensions)) != len(self.extensions):
            raise ValueError('duplicate extension sources')
        if not _ID.fullmatch(self.profile_id):
            raise ValueError("harness profile id must be a stable identifier")
        if not isinstance(self.model_catalog, str) or not self.model_catalog.strip():
            raise ValueError("model catalog must be a non-empty path")
        if self.subscription_catalog is not None and (
            not isinstance(self.subscription_catalog, str) or not self.subscription_catalog.strip()
        ):
            raise ValueError('subscription catalog must be a non-empty path')
        if self.model_profile is not None and (
            not isinstance(self.model_profile, str) or not self.model_profile.strip()
        ):
            raise ValueError("model profile must be a non-empty string or null")
        if not isinstance(self.artifact_bindings, Mapping) or any(not isinstance(k, str) or not isinstance(v, str) or not k or not v for k, v in self.artifact_bindings.items()):
            raise ValueError("artifact bindings must map slot names to references")
        object.__setattr__(self, "artifact_bindings", dict(self.artifact_bindings))
        object.__setattr__(self, "execution", validate_execution(self.execution))
        object.__setattr__(self, "mechanisms", tuple(self.mechanisms))
        object.__setattr__(self, 'component_documents', tuple(self.component_documents))
        if len({d.id for d in self.component_documents}) != len(self.component_documents):
            raise ValueError('component IDs must be distinct across H/S/I')
        object.__setattr__(self, 'model_roles', normalize_model_roles(self.model_roles))
        object.__setattr__(self, 'artifact_contents', dict(self.artifact_contents))
        if not isinstance(self.prompt, str) or not self.prompt.strip():
            raise ValueError("harness profile prompt must be a non-empty reference")

    def model_sources(self, config_path: str | Path) -> tuple[Path, ...]:
        paths = (self.model_catalog,) if self.subscription_catalog is None else (
            self.model_catalog, self.subscription_catalog)
        resolved = tuple((Path(config_path).parent / path).resolve() for path in paths)
        if len(set(resolved)) != len(resolved):
            raise ValueError('primary and subscription catalogs must use different files')
        return resolved

    def resolved_model_roles(self, executor: str) -> dict[str, str]:
        """Resolve inherited bindings against the current executor without pinning them."""
        return resolve_model_roles(self.model_roles, executor)

    @property
    def profile_hash(self) -> str:
        payload = self.to_runtime_dict()
        if self.component_documents or self.model_roles:
            payload = {'runtime': payload, 'settings': dict(self.component_settings), 'models': dict(self.model_roles)}
            if not self.configured:
                payload['documents'] = [d.to_dict() for d in self.component_documents]
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return "sha256:" + hashlib.sha256(encoded).hexdigest()

    def to_runtime_dict(self) -> dict[str, Any]:
        """Return resolved runtime inputs, independent of authored file encoding."""
        result = {
            "model": {
                "catalog": self.model_catalog,
                **({"subscriptions": self.subscription_catalog} if self.subscription_catalog else {}),
                "profile": self.model_profile,
            },
            "mechanisms": [item.to_dict() for item in self.mechanisms],
        }
        if self.extensions:
            result['extensions'] = list(self.extensions)
        if self.prompt != DEFAULT_PROMPT_ID:
            result["prompt"] = self.prompt
        if self.artifact_bindings:
            result["artifact_bindings"] = dict(self.artifact_bindings)
        if self.execution:
            result['execution'] = dict(self.execution)
        return result

    def to_dict(self, *, references=True):
        groups: dict[str, dict[str, Any]] = {role: {} for role in ('H', 'S', 'I')}
        for document in self.component_documents:
            groups[document.role][document.id] = (dict(document.reference) if references and document.reference
                                                else {'inline': document.to_dict()})
        roles = {**self.model_roles, **({'executor': self.model_profile} if self.model_profile else {})}
        ordered = ({'executor': roles['executor']} if 'executor' in roles else {})
        ordered.update({role: binding for role, binding in roles.items() if role != 'executor'})
        return {'models': {'roles': {role: dict(binding) if isinstance(binding, Mapping) else binding
                                     for role, binding in ordered.items()}},
                **groups, **({'extensions': list(self.extensions)} if self.extensions else {})}


@dataclass(frozen=True)
class HarnessConfig:
    default_profile: str
    profiles: Mapping[str, HarnessProfile] = field(default_factory=dict)
    profile_errors: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        profiles = dict(self.profiles)
        if not profiles:
            raise ValueError("harness config requires at least one profile")
        if any(key != value.profile_id for key, value in profiles.items()):
            raise ValueError("harness profile mapping keys must match profile IDs")
        if self.default_profile not in profiles and self.default_profile not in self.profile_errors:
            raise ValueError(
                f"unknown default harness profile: {self.default_profile!r}"
            )
        object.__setattr__(self, "profiles", profiles)

    def select(self, profile_id: str | None = None) -> HarnessProfile:
        selected = profile_id or self.default_profile
        if selected in self.profile_errors:
            raise ValueError(self.profile_errors[selected])
        try:
            return self.profiles[selected]
        except KeyError as exc:
            available = ", ".join(sorted(self.profiles))
            raise ValueError(
                f"unknown harness profile {selected!r} (available: {available})"
            ) from exc

    def to_dict(self, *, references=True) -> dict[str, Any]:
        if self.profile_errors:
            raise ValueError("Repair and reload the unavailable profiles before saving: "
                             + ", ".join(sorted(self.profile_errors)))
        network = {profile.network_file for profile in self.profiles.values()}
        if len(network) != 1:
            raise ValueError("Network configuration must be shared by all profiles")
        network_file = next(iter(network))
        catalogs = {profile.model_catalog for profile in self.profiles.values()}
        if len(catalogs) != 1 or any(profile.subscription_catalog for profile in self.profiles.values()):
            raise ValueError("System profiles require one shared model catalog; run explicit conversion")
        profiles = {key: self.profiles[key].to_dict(references=references) for key in sorted(self.profiles)}
        return {
            "models": {"file": next(iter(catalogs))},
            **({"network": {"file": network_file}} if network_file is not None else {}),
            "default_profile": self.default_profile,
            "profiles": profiles,
        }


def load_harness_config(path: str | Path) -> HarnessConfig:
    return _read_system(path, legacy_model_references=False)


def inspect_harness_sources(path: str | Path) -> HarnessConfig:
    """Load valid profiles for offline inspection while retaining unavailable profiles."""
    return _read_system(path, legacy_model_references=False, collect_errors=True)


def read_legacy_model_references(path: str | Path) -> HarnessConfig:
    """Read older model references solely as input to explicit conversion."""
    return _read_system(path, legacy_model_references=True)


def _read_system(path: str | Path, *, legacy_model_references: bool, collect_errors=False) -> HarnessConfig:
    target = Path(path)
    reader = DocumentReader()
    raw = reader.read(target) or {}
    if not isinstance(raw, Mapping):
        raise ValueError("harness config must be a mapping")
    _reject_unknown(
        raw,
        {"default_profile", "profiles", "network", "models"},
        "harness config",
    )
    default_profile = raw.get("default_profile")
    if not isinstance(default_profile, str) or not default_profile:
        raise ValueError("harness config default_profile must be a non-empty string")
    raw_profiles = raw.get("profiles")
    if not isinstance(raw_profiles, Mapping):
        raise ValueError("harness config profiles must be a mapping")
    from dataclasses import replace
    network_file = None
    if 'network' in raw:
        network = mapping(raw['network'], {'file'}, 'network reference')
        network_file = network.get('file')
        if not isinstance(network_file, str) or not network_file.strip():
            raise ValueError('network.file must be a nonempty path')
        reader.reference(network, target.resolve())
    shared_catalog = None if legacy_model_references else "models.yaml"
    if "models" in raw:
        model_reference = mapping(raw["models"], {"file"}, "system model catalog")
        shared_catalog = model_reference.get("file")
        if not isinstance(shared_catalog, str) or not shared_catalog.strip():
            raise ValueError("models.file must be a nonempty path")
    if shared_catalog is not None:
        reader.capture(target.resolve().parent / Path(shared_catalog))
    profiles = {}
    profile_errors = {}
    for profile_id, value in raw_profiles.items():
        profile_reader = DocumentReader()
        profile_reader.sources.update(reader.sources)
        try:
            profile = _component_profile(profile_id, value, target.resolve(), profile_reader, shared_catalog)
        except (TypeError, ValueError, OSError) as exc:
            if not collect_errors:
                raise
            profile_errors[profile_id] = f"Profile {profile_id!r}: {exc}"
        else:
            profiles[profile_id] = replace(profile, network_file=network_file,
                source_files=tuple(profile_reader.sources.values()))
    if not profiles and profile_errors:
        raise ValueError(profile_errors.get(default_profile, next(iter(profile_errors.values()))))
    return HarnessConfig(default_profile, profiles, profile_errors)


def _component_profile(profile_id, raw, target, reader, shared_catalog=None):
    mapping(raw, {'models', 'H', 'S', 'I', 'extensions'}, 'system profile')
    sources = raw.get('extensions', [])
    if not isinstance(sources, list) or any(not isinstance(v, str) or not v for v in sources):
        raise ValueError('extensions must be a list of source strings')
    sources = tuple(v if v.startswith('entrypoint:') else str((target.parent / v).expanduser().resolve()) for v in sources)
    model_fields = {'roles'} if shared_catalog is not None else {'catalog', 'subscriptions', 'roles'}
    models = mapping(raw.get('models'), model_fields, 'profile models')
    roles = models.get('roles', {})
    if not isinstance(roles, dict):
        raise ValueError('model roles must be a mapping')
    documents = []
    for role in ('H', 'S', 'I'):
        entries = raw.get(role, {})
        if not isinstance(entries, dict):
            raise ValueError(role + ' components must be a mapping')
        for name, reference in entries.items():
            if isinstance(reference, dict) and 'default' in reference:
                mapping(reference, {'default', 'enabled'}, 'default component reference')
                if reference['default'] is not True or type(reference.get('enabled', True)) is not bool:
                    raise ValueError('default component reference requires true and an optional boolean enabled')
                value = {'id': name, 'role': role, 'implementation': name,
                         'enabled': reference.get('enabled', True), 'parameters': {}}
                origin = target
            else:
                value, origin = reader.reference(reference, target)
            document = ComponentConfiguration.from_dict(value, source=str(origin), reference=reference)
            if document.id != name or document.role != role:
                raise ValueError('component ID/role differs from its configuration position: ' + str(name))
            documents.append(document)
    return HarnessProfile(profile_id, model_catalog=shared_catalog or models.get('catalog', 'models.yaml'),
                          subscription_catalog=models.get('subscriptions'), model_profile=roles.get('executor'), model_roles=roles,
                          component_documents=tuple(documents), extensions=sources)


def save_harness_config(path: str | Path, config: HarnessConfig) -> None:
    """Atomically replace a public profile file without storing credentials."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = yaml.safe_dump(
        config.to_dict(),
        allow_unicode=True,
        sort_keys=False,
    )
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            Path(temporary).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _reject_unknown(
    raw: Mapping[Any, Any], allowed: set[str], location: str
) -> None:
    unknown = sorted(str(key) for key in raw if key not in allowed)
    if unknown:
        raise ValueError(f"unknown {location} fields: {', '.join(unknown)}")


__all__ = [
    "DEFAULT_HARNESS_CONFIG_NAME",
    "HarnessProfile",
    "HarnessConfig",
    "load_harness_config",
    "save_harness_config",
]
