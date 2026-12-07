"""Explicitly consolidate declared model catalogs without loading credentials."""

import argparse
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from fruitfly_agent.providers.registry import load_model_specs, read_model_catalog
from fruitfly_agent.runtime_spec.profiles import read_legacy_model_references

from .persistence import FileTransaction, write_bytes


def consolidate_catalogs(config_path: Path, *, apply: bool = False) -> Path:
    """Write a new catalog and switch the system references in one transaction."""
    config_path = config_path.resolve()
    initial_config = config_path.read_bytes()
    config = read_legacy_model_references(config_path)
    sources = {profile.model_sources(config_path) for profile in config.profiles.values()}
    if len(sources) != 1:
        raise ValueError("Profiles have different catalog scopes; consolidation would change alias visibility")
    catalogs = next(iter(sources))
    authored_system = yaml.safe_load(initial_config)
    if len(catalogs) == 1:
        catalog = catalogs[0]
        if "models" in authored_system:
            return catalog
        backup = config_path.with_suffix(".yaml.before-consolidation.bak")
        files = FileTransaction.capture((config_path, catalog, backup))
        if files.originals[config_path] != initial_config:
            raise ValueError("Configuration changed while loading; retry")
        if files.originals[backup] is not None or backup.is_symlink():
            raise ValueError("Consolidation backup already exists")
        load_model_specs(catalog)
        if apply:
            for profile in config.profiles.values():
                for source in profile.source_files:
                    source.check()
            with files.writing((backup, config_path)):
                write_bytes(backup, initial_config)
                write_bytes(config_path, yaml.safe_dump(
                    config.to_dict(), sort_keys=False, allow_unicode=True).encode())
        return catalog

    target = config_path.with_name("models.unified.yaml")
    backup = config_path.with_suffix(".yaml.before-consolidation.bak")
    files = FileTransaction.capture((config_path, *catalogs, target, backup))
    if files.originals[config_path] != initial_config:
        raise ValueError("Configuration changed while loading; retry")
    if any(path.exists() or path.is_symlink() for path in (target, backup)):
        raise ValueError("Consolidation destination or backup already exists")

    expected = load_model_specs(*catalogs)
    combined: dict = {"models": {}, "connections": {}}
    for path in catalogs:
        authored = read_model_catalog(path)
        for field in ("models", "connections", "metadata"):
            values = authored.get(field, {})
            current = combined.setdefault(field, {})
            if current.keys() & values.keys():
                raise ValueError(f"Overlapping {field} entries in declared catalogs")
            current.update(values)

    updated = replace(config, profiles={
        name: replace(profile, model_catalog=target.name, subscription_catalog=None)
        for name, profile in config.profiles.items()
    })
    catalog_bytes = yaml.safe_dump(combined, sort_keys=False, allow_unicode=True).encode()
    config_bytes = yaml.safe_dump(updated.to_dict(), sort_keys=False, allow_unicode=True).encode()
    with TemporaryDirectory() as directory:
        candidate = Path(directory) / target.name
        candidate.write_bytes(catalog_bytes)
        if load_model_specs(candidate) != expected:
            raise ValueError("Consolidation changed resolved model definitions")

    if apply:
        for profile in config.profiles.values():
            for source in profile.source_files:
                source.check()
        with files.writing((target, backup, config_path)):
            write_bytes(backup, initial_config)
            write_bytes(target, catalog_bytes)
            write_bytes(config_path, config_bytes)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="Write the catalog, backup and updated references")
    args = parser.parse_args()
    try:
        target = consolidate_catalogs(args.config, apply=args.apply)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(f"{'Catalog' if args.apply else 'Preview catalog'}: {target}")


if __name__ == "__main__":
    main()
