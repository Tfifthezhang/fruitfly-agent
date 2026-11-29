"""Supply compact source text through the ordinary attributed reader."""
import json
from .catalog import WorkspaceEvidence


def initial_evidence(workspace, settings):
    paths = set(workspace.paths())
    workspace.files['context/material-index.json'] = json.dumps({
        'files': sorted(paths), 'scope': 'Authorized file paths; directory prefixes are not files.'}).encode()
    # Summaries establish per-case navigation; original witnesses still require reading.
    candidates = ['context/overview.json', 'context/statistics.json']
    candidates += sorted(p for p in paths if p.startswith('context/summaries/'))
    remaining = min(settings.read.default_characters,
                    max(0, workspace.access.remaining_characters(settings.supply.max_characters)))
    supplied = []
    reader = WorkspaceEvidence(workspace, settings=settings)
    for path in candidates:
        if path not in paths or remaining <= 0:
            continue
        text = workspace.read(path).decode('utf-8')
        if len(text) > remaining:
            continue
        page = reader.read(path, limit=max(1, len(text)))
        if page.get('status') == 'budget_exhausted':
            break
        supplied.append(page)
        remaining -= len(page['text'])
    return {'sources': supplied, 'material_index': 'context/material-index.json',
            'scope': 'Only returned text was supplied. Other files require reading.'}
