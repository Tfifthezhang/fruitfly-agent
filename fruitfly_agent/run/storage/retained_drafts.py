"""Stage human edits against one retained entry before atomic publication."""
import difflib
from datetime import datetime, timezone
import json
import os
import re
import stat

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash


def _document(entry, *, include_revision=True):
    metadata = {key: entry[key] for key in ('description', 'applicability')}
    if include_revision:
        metadata['base_revision'] = content_hash(canonical_json(entry))
    return '---\n' + json.dumps(metadata, ensure_ascii=False, indent=2) + '\n---\n' + entry['body'] + '\n'


def edit_retained_draft(store, target, identity, action, *, seed):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', identity):
        raise ValueError('invalid retained document identity')
    directory = store.root / 'edits'
    path = directory / (identity + '.md')
    if directory.is_symlink():
        raise ValueError('retained draft directory cannot be a symlink')

    def entries_for(state):
        reference = state['libraries'].get(target.library_id)
        text = store.artifacts.read_text(reference) if reference else seed
        entries = target.validate_documents(json.loads(text))
        entry = next((row for row in entries if row['id'] == identity), None)
        if entry is None:
            raise ValueError('retained document is unavailable')
        return entries, entry

    if action == 'edit':
        _, entry = entries_for(store.read())
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            if path.is_symlink() or not path.is_file():
                raise ValueError('invalid retained draft file') from None
            return 'existing draft at ' + str(path)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(_document(entry))
        return 'draft at ' + str(path)

    store.read()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as binary_stream:
        if not stat.S_ISREG(os.fstat(binary_stream.fileno()).st_mode):
            raise ValueError('invalid retained draft file')
        data = binary_stream.read(64_001)
    if len(data) > 64_000:
        raise ValueError('retained draft exceeds the size limit')
    opening, _, remainder = data.decode('utf-8').partition('\n')
    metadata, delimiter, body = remainder.partition('\n---\n')
    if opening != '---' or not delimiter:
        raise ValueError('retained draft must have a metadata block and Markdown body')
    values = json.loads(metadata)
    if not isinstance(values, dict) or set(values) != {'description', 'applicability', 'base_revision'}:
        raise ValueError('invalid retained draft metadata')
    base_revision = values.pop('base_revision')
    values['body'] = body.removesuffix('\n')
    confirmation = content_hash(data.decode('utf-8')).split(':', 1)[1]

    def prepare(state):
        entries, entry = entries_for(state)
        if content_hash(canonical_json(entry)) != base_revision:
            raise ValueError('retained entry changed since the draft was created; draft preserved')
        updated = {**entry, **values}
        validated = target.validate_documents([updated if row is entry else row for row in entries])
        diff = ''.join(difflib.unified_diff(_document(entry, include_revision=False).splitlines(keepends=True),
                                          _document(updated, include_revision=False).splitlines(keepends=True),
                                          fromfile='saved', tofile='draft'))
        return validated, diff

    if action == 'apply':
        _, diff = prepare(store.read())
        if not diff:
            return 'draft has no changes'
        return '\n' + diff + f'Confirm with /memory apply {identity} {confirmation}'
    if action != 'apply:' + confirmation:
        raise ValueError('draft changed after preview; run /memory apply again')

    def publish(state):
        updated, diff = prepare(state)
        if not diff:
            raise ValueError('draft has no changes')
        reference = store.artifacts.put_text(canonical_json(updated)).artifact_id
        operation_id = 'edit-' + content_hash(target.library_id + ':' + identity + ':' + confirmation)[7:]
        result = {'id': operation_id, 'library_id': target.library_id,
                  'timestamp': datetime.now(timezone.utc).isoformat(), 'added': [],
                  'updated': [identity], 'removed': [], 'evidence': []}
        state['libraries'][target.library_id] = reference
        state['operations'][operation_id] = {'operation': 'edit', 'request_id': confirmation,
            'status': 'completed', 'result': store.artifacts.put_text(canonical_json(result)).artifact_id}

    store.mutate(publish)
    return 'saved; the next checked session refresh will load the update'
