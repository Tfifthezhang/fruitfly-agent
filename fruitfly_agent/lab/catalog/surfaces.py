"""Describe registered configuration surfaces and prepared inputs."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Callable
from fruitfly_agent.improvement.contracts.optimization import OptimizationSpec


@dataclass(frozen=True)
class PreparedContent:
    parameters: dict
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConfigurationSurface:
    id: str
    role: str
    binding: str
    key: str
    normalize: Callable
    encode: Callable = lambda parameters: parameters['text']
    decode: Callable = lambda text: {'text': text}
    edit_options: Callable | None = None
    restore: Callable = lambda parameters, text: json.loads(text)
    allow_disabled: bool = False
    default: Callable | None = None
    reference: Callable | None = None
    standalone: bool = False
    default_resource: tuple[str, str] | None = None
    optimization: OptimizationSpec | None = None
    target_factory: Callable | None = None
    kind: str = 'instructions'
    schema: str = 'text-v1'
    artifact_slot: str | None = None
    storage_scope: str = 'workspace'
    storage_directory: str | None = None
    validate_grants: Callable | None = None
    capture_personal: Callable | None = None
    prepare_inputs: Callable | None = None
    content_directory: str | None = None
    materialize_content: Callable | None = None

    def __post_init__(self):
        for callback in (self.capture_personal, self.prepare_inputs, self.materialize_content):
            if callback is not None and not callable(callback):
                raise TypeError('content preparation must be callable')
        if self.content_directory is not None and not re.fullmatch(r'[a-z][a-z0-9-]*', self.content_directory):
            raise ValueError('content directory must be an owned directory name')
        if self.storage_scope not in {'workspace', 'user'}:
            raise ValueError('unsupported retained storage scope')
        if self.storage_directory is not None and (
                self.storage_scope != 'workspace' or self.kind != 'retained-collection'
                or not re.fullmatch(r'[a-z][a-z0-9-]*', self.storage_directory)):
            raise ValueError('retained storage directory must be one workspace directory name')
        if self.default_resource is not None:
            from fruitfly_agent.runtime_spec.documents import validate_default_resource
            validate_default_resource(self.default_resource)
        if (not isinstance(self.id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', self.id)
                or self.role not in {'H', 'S', 'I'}
                or self.binding not in {'prompt', 'artifact', 'configuration', 'settings'}):
            raise ValueError('configuration surface needs a stable ID, H/S/I role and supported binding')
        if self.binding != 'prompt' and not self.key:
            raise ValueError('configuration binding requires an owned key')
        if any(not callable(value) for value in (self.normalize, self.encode, self.decode, self.restore)):
            raise TypeError('configuration surface operations must be callable')
        if self.validate_grants is not None and not callable(self.validate_grants):
            raise TypeError('configuration grant validator must be callable')
        if self.edit_options is not None and not callable(self.edit_options):
            raise TypeError('configuration edit normalizer must be callable')
        if self.default is not None and not callable(self.default):
            raise TypeError('configuration default must be callable')
        if self.reference is not None and not callable(self.reference):
            raise TypeError('configuration reference must be callable')
        if type(self.standalone) is not bool:
            raise TypeError('standalone must be boolean')
        if (self.optimization is None) != (self.target_factory is None):
            raise ValueError('editable surface must declare both optimization and target factory')
        if self.optimization is not None and self.optimization.role != self.role:
            raise ValueError('surface optimization role must match its owner')
        if self.artifact_slot is not None and self.artifact_slot != self.id:
            raise ValueError('surface artifact slot must match its registered identity')


def configuration_surfaces(catalog):
    surfaces = {}
    for definition in catalog.definitions():
        for surface in definition.configuration_surfaces:
            if surface.id in surfaces:
                raise ValueError('duplicate configuration surface: ' + surface.id)
            surfaces[surface.id] = (definition.descriptor.mechanism_id, surface)
    return surfaces
