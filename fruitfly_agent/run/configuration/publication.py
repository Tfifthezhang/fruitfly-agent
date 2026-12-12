"""Capture source identities for the just-published profiles."""
from dataclasses import replace
from pathlib import Path


def saved_configuration(candidate, published, config_path):
    import hashlib
    from fruitfly_agent.runtime_spec.documents import DocumentSource
    profiles = {}
    for key, profile in candidate.profiles.items():
        sources = {}
        published_profile = published.profiles[key]
        paths = [config_path]
        paths.extend(Path(document.source) for document in published_profile.component_documents
                     if document.source and "file" in document.reference)
        paths.extend(path for path in published_profile.model_sources(config_path) if path.is_file())
        if profile.network_file is not None:
            from .network import network_path
            paths.append(network_path(config_path, profile.network_file))
        for path in dict.fromkeys(paths):
            sources[str(path)] = DocumentSource(str(path), hashlib.sha256(path.read_bytes()).hexdigest())
        sources.update((source.path, source) for source in profile.source_files if source.path.startswith('package:'))
        profiles[key] = replace(profile, network_content=None, source_files=tuple(sources.values()))
    return replace(candidate, profiles=profiles)
