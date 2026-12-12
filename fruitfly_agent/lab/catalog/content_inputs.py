"""Resolve and prepare owner-declared content and workspace resources."""
from __future__ import annotations

import json
from pathlib import Path

from fruitfly_agent.improvement.contracts.versions import SnapshotFile
from .surfaces import PreparedContent, configuration_surfaces
from .normalization import configure_profile
from .bindings import bind_component_changes


def configuration_resources(profile, catalog, workspace):
    """Capture only explicit owner-declared state; never discover unrelated files."""
    files: dict[str, SnapshotFile] = {}
    for item in catalog.resolve(profile.mechanisms):
        capture = item.definition.configuration_snapshot
        if capture is not None:
            for entry in capture(item.parameters, Path(workspace).resolve()).files:
                if entry.path in files and entry != files[entry.path]:
                    raise ValueError('configuration resources disagree: ' + entry.path)
                files[entry.path] = entry
    return tuple(files[key] for key in sorted(files))


def prepare_content_inputs(profile, catalog, workspace, personal_documents, source_files=None, diagnostics=None):
    """Capture owner content explicitly before synchronous runtime assembly."""
    from fruitfly_agent.improvement.contracts.components import ComponentBinding
    if source_files is not None:
        import tempfile
        with tempfile.TemporaryDirectory(prefix='fruitfly-content-') as directory:
            root = Path(directory)
            for name, data in source_files.items():
                path = Path(name)
                if path.is_absolute() or '..' in path.parts:
                    raise ValueError('captured project resource must be relative')
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            return prepare_content_inputs(profile, catalog, root, personal_documents, diagnostics=diagnostics)
    profile = configure_profile(profile, catalog)
    active = {item.definition.descriptor.mechanism_id: item.parameters
              for item in catalog.resolve(profile.mechanisms)}
    bindings = []
    for key, (owner, surface) in configuration_surfaces(catalog).items():
        if owner not in active or surface.prepare_inputs is None:
            continue
        values = surface.prepare_inputs(profile.component_settings[key], active[owner],
                                        workspace, personal_documents.get(key))
        if isinstance(values, PreparedContent):
            if diagnostics is not None:
                diagnostics.extend(values.diagnostics)
            values = values.parameters
        bindings.append(ComponentBinding(key, 'configuration', 'component.' + key,
                                         json.dumps(surface.normalize(values))))
    return bind_component_changes(profile, tuple(bindings), catalog=catalog) if bindings else profile


def personal_source_loaders(profile, catalog):
    """Bind enabled owner source policies for one exact prepared profile."""
    active = {item.definition.descriptor.mechanism_id: item.parameters
              for item in catalog.resolve(profile.mechanisms)}
    return {key: lambda root, existing, capture=surface.capture_personal, values=active[owner]: capture(root, values, existing)
            for key, (owner, surface) in configuration_surfaces(catalog).items()
            if surface.capture_personal is not None and owner in active}
