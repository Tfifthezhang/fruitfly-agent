"""Validate a candidate against its parent, artifact and prepared runtime."""


def check_version(record, *, versions, system_version, targets, store, read_artifact):
    reference = dict(record.evidence).get("Version candidate")
    if reference is None:
        return
    candidate = versions.versions.read_candidate(reference)
    if candidate.parent != system_version():
        store.update(record.candidate_id, status="stale")
        raise ValueError("candidate parent H/I/S changed; create a new experiment")
    target = targets.get(record.target)
    if target is None or target.snapshot().role != record.role:
        raise ValueError('candidate target is unavailable')
    text = read_artifact(record.artifact_id)
    target.validate(text)
    expected = versions.text_candidate(candidate.parent, target.snapshot(), text)
    if candidate != expected:
        raise ValueError("candidate artifact differs from its declared version change")


def check_runtime(record, manifest, *, cwd, versions):
    reference = dict(record.evidence).get("Version candidate")
    if reference and dict(record.evidence).get('Experiment'):
        import json
        path = cwd / dict(record.evidence)["Experiment"]
        if (not path.resolve().is_relative_to(cwd)
                or any(p.is_symlink() for p in (path, *path.parents))):
            raise ValueError("candidate experiment must remain in its owned workspace")
        experiment = json.loads(path.read_text(encoding="utf-8"))
        if manifest["models"] != experiment["models"] or manifest.get("permissions") != experiment["permissions"]:
            raise ValueError("prepared runtime model or permission conditions changed from the experiment")
    if reference:
        candidate = versions.versions.read_candidate(reference)
        if versions.freeze(manifest=manifest) != candidate.version:
            raise ValueError("prepared runtime differs from the verified candidate H/I/S")
