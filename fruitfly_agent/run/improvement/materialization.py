"""Bind candidate exports to the frozen baseline and state."""


def prepare_materialization(directory, *, profile, config_path, catalog, read_artifact, state_files):
    from copy import deepcopy
    import json
    from dataclasses import asdict
    from fruitfly_agent.lab.catalog import bind_component_changes, materialize_system
    from fruitfly_agent.run.configuration.resolution import model_catalog_path
    profile = deepcopy(profile)
    model_path = model_catalog_path(profile, config_path)
    from fruitfly_agent.providers.registry import model_catalog_companions
    companions = model_catalog_companions(*profile.model_sources(config_path))
    frozen_models = directory / 'baseline-models.yaml'
    resources = state_files()
    with frozen_models.open('xb') as stream:
        stream.write(model_path.read_bytes())
    def materialize(candidate, registry, destination):
        bound = bind_component_changes(profile, registry.export(candidate.harness, changed_only=False), catalog=catalog)
        path = materialize_system(bound, destination / 'config.yaml', catalog=catalog,
            artifact_reader=read_artifact, model_source=frozen_models, model_companions=companions,
            resources=resources)
        (destination / 'changes.json').write_text(json.dumps({
            'parent': asdict(candidate.parent), 'candidate_id': candidate.candidate_id,
            'changed_components': candidate.changed_ids,
            'changes': [{'component_id': name, 'before': asdict(candidate.base.component(name)),
                'after': asdict(candidate.harness.component(name))} for name in candidate.changed_ids],
            'reasons': [asdict(r) for r in candidate.reasons]},
            ensure_ascii=False, indent=2), encoding='utf-8')
        return path
    return materialize
