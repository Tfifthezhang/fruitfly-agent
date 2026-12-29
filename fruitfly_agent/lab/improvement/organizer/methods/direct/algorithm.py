"""Direct lossless passthrough organizer (zero LLM calls)."""
from __future__ import annotations

from dataclasses import asdict

from fruitfly_agent.improvement.contracts.organization import EvidenceView
from fruitfly_agent.improvement.contracts.tasks import Resource
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from ...instructions import OrganizerInstructions
from ...publication import publish_investigation
from ...workspace import build_workspace
from ....evidence.packets import reflection_packet
from ..contrastive.extractor import build_contrastive_dossier


class DirectOrganizer:
    """Deterministic zero-LLM organizer forwarding 100% chronological events."""

    implementation_id = 'direct-passthrough-v1'

    def __init__(self, config, artifacts, *, instructions=None, settings=None, runtime_factory=None, options=None):
        self.config = config
        self.artifacts = artifacts
        self.instructions = instructions or OrganizerInstructions()
        self.options = dict(options or {})

    async def organize(self, request, services):
        return await services.operation(self._organize(request, services), stage='organizer')

    async def _organize(self, request, services):
        services.check()
        workspace, batch = build_workspace(request, self.artifacts, record=services.record)
        dossier, citation_map = build_contrastive_dossier(
            request, workspace, self.artifacts, max_events=None, lossless=True,
        )
        dossier_entry = next((row for row in citation_map if row.get('role') == 'dossier'), None)
        sections = []
        if dossier_entry is not None:
            sections.append({
                'title': 'Direct lossless chronological dossier (no LLM summary)',
                'summary': 'All execution events retained in original chronological order without LLM compression.',
                'sources': [{'path': dossier_entry['path'], 'citation_id': dossier_entry['citation_id']}],
            })
        guide = {
            'schema_version': 2,
            'sections': sections,
            'findings': [],
        }
        packet = reflection_packet(request, workspace, batch, guide)
        packet['contrastive_dossier'] = {
            'lossless': True,
            'direct_passthrough': True,
            'failures': [
                {k: m[k] for k in ('run_id', 'task_name', 'role', 'primary_stage', 'sub_mechanism',
                                   'outcome_type', 'elapsed_seconds', 'unfinished_calls',
                                   'captured_files', 'total_events', 'retained_events', 'lossless',
                                   'harness_signals', 'locators', 'critical_events')
                 if k in m}
                for m in dossier['failures']
            ],
            'success_anchors': [
                {k: m[k] for k in ('run_id', 'task_name', 'role', 'primary_stage', 'sub_mechanism',
                                   'outcome_type', 'elapsed_seconds', 'captured_files',
                                   'total_events', 'retained_events', 'lossless',
                                   'harness_signals', 'locators', 'critical_events')
                 if k in m}
                for m in dossier['success_anchors']
            ],
        }
        values = {
            **publish_investigation(guide, workspace, request.records),
            'batch.json': batch,
            'guide.json': guide,
            'contrastive-dossier.json': dossier,
            'reflection-packet.json': {**packet, 'group_findings': []},
            'parts.json': {'parts': [], 'scope': 'Direct lossless passthrough; zero organizer LLM calls.'},
            'sources.json': {'sources': [{'path': r['path'], 'citation_id': r['citation_id']} for r in citation_map],
                             'scope': 'Full chronological deterministic slices.'},
        }
        resources = tuple(
            Resource('organization/' + path, self.artifacts.put(canonical_json(value).encode('utf-8')), 'application/json', 'diagnostic')
            for path, value in values.items()
        )
        view = EvidenceView(
            resources,
            tuple(sorted(set(workspace.references.values()))),
            self.implementation_id,
            content_hash(canonical_json(asdict(self.instructions))),
        )
        services.record('organization-result', identity=view.identity, instructions_id=view.instructions_id,
                        llm_calls=0, lossless=True)
        return view
