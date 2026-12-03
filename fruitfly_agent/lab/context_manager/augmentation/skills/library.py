"""One effective library for packaged, workspace and candidate Skill text."""
from base64 import b64decode
from importlib.resources import files
from pathlib import Path
import yaml

from fruitfly_agent.improvement.contracts.versions import SnapshotFile, StateSnapshot, canonical_json
from fruitfly_agent.lab.catalog.adapters.collections import DocumentsTarget, collection_surface, parse_documents
from fruitfly_agent.improvement.contracts.text import TEXT_TARGET_PREFIX
from fruitfly_agent.improvement.contracts.versions import STATE_SNAPSHOTS_COMPONENT
from fruitfly_agent.lab.context_manager.augmentation.skills.methods.indexed_documents.parser import Skill, load_skills
from fruitfly_agent.lab.catalog.adapters.collections import merge_personal_documents
from .resources import SkillResources, capture_skills
from .packages import package_entry, validate_skills


def builtin_entries():
    root = files(__package__).joinpath('builtin')
    manifest = yaml.safe_load(root.joinpath('manifest.yaml').read_text(encoding='utf-8'))
    result = []
    for name in manifest['skills']:
        raw = root.joinpath(name, 'SKILL.md').read_text(encoding='utf-8')
        header, body = raw.split('---', 2)[1:]
        meta = yaml.safe_load(header)
        # Repository navigation is not a portable runtime reference.
        body = body.replace('[Up: Built-in coding Skills](../README.md)\n\n', '')
        skill = Skill(
            meta['name'],
            meta['description'],
            body.strip(),
            name,
            disable_model_invocation=bool(meta.get('disable-model-invocation', False)),
            source_text=raw,
        )
        result.append(package_entry(skill, {}, 'FruitFlyAgent builtin', '0.1', 'MIT'))
    return validate_skills(result)


def capture_library(entries, workspace):
    entries = validate_skills(entries)
    skills, documents, binary = [], [], {}
    for entry in sorted(entries, key=lambda e: e['id']):
        directory = '.fruitfly/skill-library/' + entry['id']
        path = directory + '/SKILL.md'
        raw = '---\n' + yaml.safe_dump({'name': entry['name'], 'description': entry['description'],
            'disable-model-invocation': entry['disabled'], **entry.get('standard_metadata', {})}, sort_keys=False) + '---\n\n' + entry['body']
        skills.append(Skill(entry['name'], entry['description'], entry['body'], str(workspace / path), entry['disabled'], raw))
        documents.append(SnapshotFile(path, raw))
        documents.extend(SnapshotFile(directory + '/' + p, text) for p, text in sorted(entry['references'].items()))
        bundled = entry.get('bundled_files', {})
        if bundled:
            documents.append(SnapshotFile(directory + '/.bundled-files.json', canonical_json(bundled)))
            binary.update({directory + '/' + name: b64decode(encoded, validate=True)
                           for name, encoded in bundled.items()})
    return SkillResources(workspace, tuple(skills),
        StateSnapshot(tuple(documents), roots=('.fruitfly/skill-library',)), (), binary)


def state_surface():
    def normalize(parameters):
        if (not isinstance(parameters, dict) or set(parameters) != {'content'}
                or not isinstance(parameters['content'], dict) or set(parameters['content']) != {'documents'}
                or not isinstance(parameters['content']['documents'], str)):
            raise ValueError('Skill state requires content.documents')
        text = parameters['content']['documents']
        if text:
            text = canonical_json(validate_skills(parse_documents(text)))
        return {'content': {'documents': text}}
    return collection_surface('skill-library', normalize=normalize,
        default_resource=(__package__, 'skill-library.yaml'), factory=create_target, storage_directory='skills', capture_personal=capture_personal, prepare_inputs=prepare_inputs, content_directory='skills', materialize_content=materialize_content)


def skill_entry_scope(entry, *, user_ids=frozenset()):
    source = str((entry.get('origin') or {}).get('source') or '')
    if source == 'FruitFlyAgent builtin':
        return 'builtin'
    if entry.get('id') in user_ids or source.startswith('user:'):
        return 'user'
    return 'project'


def create_target(state, context, parameters):
    values = parameters['content']
    personal_raw = (getattr(context, 'personal_documents', {}).get('skill-library')
                    if context.model_parameters.get('enable_user', True) else None)
    user_ids = frozenset(e['id'] for e in parse_documents(personal_raw)) if personal_raw else frozenset()
    if values['documents']:
        entries = validate_skills(parse_documents(values['documents']))
    else:
        entries = builtin_entries() if context.model_parameters.get('enable_builtin', True) else []
        if context.model_parameters.get('enable_project', True):
            from .discovery import discover, PROJECT_ROOTS
            discovered, diagnostics = discover(context.workspace,
                (context.model_parameters['root'], *PROJECT_ROOTS))
            entries.extend(discovered)
        entries = validate_skills(entries)
    entries = validate_skills(merge_personal_documents(entries, personal_raw))
    target = DocumentsTarget(state_surface(), {'documents': canonical_json(entries)}, label='Installed Skills', kind='skill',
        validate_documents=validate_skills, mutable={'description', 'body', 'references'},
        visible=lambda entry: not entry['disabled'],
        text_budget=16_000_000,
        freeze_documents=lambda documents: capture_library(documents, context.workspace).freeze())
    from .packages import source_files
    target.source_files = source_files
    target.user_skill_ids = user_ids
    return target


def capture_personal(root, parameters, existing=None):
    if not parameters.get('enable_user', True):
        return []
    from .discovery import discover
    entries, _ = discover(root, ('skills',), scope='user')
    prior = validate_skills(parse_documents(existing)) if existing else []
    by_id = {entry['id']: entry for entry in prior}
    names = {entry['name'] for entry in entries}
    result = {entry['id']: entry for entry in prior
              if entry['name'] not in names and not entry['origin']['source'].startswith('user:')}
    for entry in entries:
        original = by_id.get(entry['id'])
        result[entry['id']] = original if original is not None and original['origin'] == entry['origin'] else entry
    return validate_skills(list(result.values()))


def prepare_inputs(parameters, values, workspace, personal):
    from .discovery import discover, PROJECT_ROOTS
    from fruitfly_agent.lab.catalog.configuration import PreparedContent
    diagnostics = []
    original = parse_documents(parameters['content']['documents']) if parameters['content']['documents'] else []
    original_by_id = {entry['id']: entry for entry in original}
    retained = [entry for entry in original if not entry['origin']['source'].startswith('project:')]
    entries = {entry['id']: entry for entry in (retained or builtin_entries())}
    if values.get('enable_project', True):
        discovered, diagnostics = discover(workspace, (values['root'], *PROJECT_ROOTS))
        names = {entry['name'] for entry in discovered}
        entries = {key: entry for key, entry in entries.items() if entry['name'] not in names or entry['origin']['source'] == 'FruitFlyAgent builtin'}
        for entry in discovered:
            prior = original_by_id.get(entry['id'])
            entries[entry['id']] = prior if prior is not None and prior['origin'] == entry['origin'] else entry
    if values.get('enable_user', True) and personal:
        entries.update({entry['id']: entry for entry in parse_documents(personal)})
    user_ids = {entry['id'] for entry in parse_documents(personal)} if personal else set()
    effective = [entry for entry in entries.values() if values.get('enable_' + skill_entry_scope(entry, user_ids=user_ids), True)]
    return PreparedContent({'content': {'documents': canonical_json(validate_skills(effective))}}, tuple(diagnostics))


def materialize_content(documents, read_artifact):
    from .packages import source_files
    result = {}
    for entry in validate_skills(parse_documents(documents)):
        for name, data in source_files(entry, read_artifact).items():
            result[entry['id'] + '/' + name] = data
    return result
