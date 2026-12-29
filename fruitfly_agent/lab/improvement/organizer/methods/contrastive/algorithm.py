"""Lightweight single-shot contrastive organizer (Contrastive Fork Card)."""
from __future__ import annotations

from dataclasses import asdict
import json
import re
from typing import Any
from uuid import uuid4

from fruitfly_agent.improvement.contracts.organization import EvidenceView
from fruitfly_agent.improvement.contracts.tasks import Resource
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from ...findings import finding_sources, validate_findings
from ...instructions import OrganizerInstructions
from ...publication import publish_investigation
from ...workspace import build_workspace
from ....evidence.packets import reflection_packet
from .extractor import build_contrastive_dossier


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r'```(?:json)?\s*(\{.*\})\s*```', cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find('{')
        end = cleaned.rfind('}')
        if start != -1 and end > start:
            cleaned = cleaned[start:end + 1]
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError('contrastive organizer output must be a JSON object')
    return data


class ContrastiveOrganizer:
    """One-round deterministic slice + single-shot contrastive synthesis organizer."""

    implementation_id = 'contrastive-organizer-v1'

    def __init__(self, config, artifacts, *, instructions=None, settings=None, runtime_factory=None, options=None):
        from ...registration import normalize
        from ....evidence.completion import model_completion
        normalized = normalize({'settings': {'method': 'contrastive', **(options or {})}})['settings']
        self.max_events_per_member = normalized['max_events_per_member']
        self.config = config
        self.artifacts = artifacts
        self.instructions = instructions or OrganizerInstructions()
        self.complete = model_completion(config)

    async def organize(self, request, services):
        return await services.operation(self._organize(request, services), stage='organizer')

    async def _organize(self, request, services):
        workspace, batch = build_workspace(request, self.artifacts, record=services.record)
        packet = reflection_packet(request, workspace, batch, {'findings': []})
        is_lossless = self.max_events_per_member == 0
        dossier, citation_map = build_contrastive_dossier(
            request, workspace, self.artifacts,
            max_events=None if is_lossless else self.max_events_per_member,
            lossless=is_lossless,
        )

        # Build compact prompt payload (with fallback truncation if huge)
        prompt_payload = {
            'invocation_requirements': request.instruction,
            'citation_map': citation_map,
            'failures': dossier['failures'],
            'success_anchors': dossier['success_anchors'],
            'group_context': dossier['group_context'],
        }
        prompt_cap = 280000 if is_lossless else 48000
        prompt_text = json.dumps(prompt_payload, ensure_ascii=False)
        if len(prompt_text) > prompt_cap:
            # Trim long event text gently while preserving all events, order, and citations.
            per_ev_cap = 800 if is_lossless else 180
            for bucket in (prompt_payload['failures'], prompt_payload['success_anchors']):
                for member in bucket:
                    for ev in member['critical_events']:
                        ev['text'] = ev['text'][:per_ev_cap]
            prompt_text = json.dumps(prompt_payload, ensure_ascii=False)
            if not is_lossless:
                prompt_text = prompt_text[:prompt_cap]
            elif len(prompt_text) > prompt_cap:
                for bucket in (prompt_payload['failures'], prompt_payload['success_anchors']):
                    for member in bucket:
                        for ev in member['critical_events']:
                            ev['text'] = ev['text'][:400]
                prompt_text = json.dumps(prompt_payload, ensure_ascii=False)

        accepted: dict[str, Any] | None = None
        source_rows: list[dict[str, Any]] = []
        valid_run_ids = {r.run_id for r in request.records}

        def accept(raw_obj: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            if set(raw_obj) != {'schema_version', 'sections', 'findings'} or raw_obj.get('schema_version') != 2:
                raise ValueError('contrastive organizer requires schema_version 2 with sections and findings')
            if not isinstance(raw_obj['sections'], list) or (request.records and not raw_obj['sections']):
                raise ValueError('nonempty batch requires at least one sourced section')
            validate_findings(raw_obj['findings'])
            rows: list[dict[str, Any]] = []
            for idx, section in enumerate(raw_obj['sections']):
                if set(section) != {'title', 'summary', 'sources'} or not all(
                        isinstance(section[k], str) and section[k].strip() for k in ('title', 'summary')):
                    raise ValueError(f'sections[{idx}] requires title, summary and sources')
                if not isinstance(section['sources'], list) or not section['sources']:
                    raise ValueError(f'sections[{idx}] requires nonempty sources')
                for src in section['sources']:
                    if (set(src) != {'path', 'citation_id'} or src['path'] not in workspace.paths()
                            or src['citation_id'] not in workspace.eligible_paths(src['path'])):
                        raise ValueError(f'sections[{idx}].sources invalid or unread citation: {src}')
                    rows.append(src)
            for finding in raw_obj['findings']:
                if (set(finding['run_ids']) | set(finding['control_ids'])) - valid_run_ids:
                    raise ValueError('finding scope exceeds supplied executions')
                for src in finding_sources(finding):
                    if (set(src) != {'path', 'citation_id'} or src['path'] not in workspace.paths()
                            or src['citation_id'] not in workspace.eligible_paths(src['path'])):
                        raise ValueError(f'finding {finding["issue_id"]} invalid citation: {src}')
                    rows.append(src)
            return raw_obj, rows

        system = self.instructions.system
        mission = self.instructions.organize
        if request.instruction.strip():
            mission += '\n\nInvocation requirements:\n' + request.instruction
        user_msg = mission + '\n\nContrastive batch dossier JSON:\n' + prompt_text

        last_err: Exception | None = None
        for attempt in range(2):
            captured: dict[str, Any] = {}
            attempt_id = uuid4().hex

            def _retain(result):
                captured['text'] = result.text if hasattr(result, 'text') else str(result)
                usage = getattr(result, 'usage', None)
                stop_reason = getattr(result, 'stop_reason', 'stop')
                services.record(
                    'response',
                    attempt_id=attempt_id,
                    role='organizer',
                    status='completed' if stop_reason == 'stop' else 'interrupted',
                    usage=usage.to_dict() if usage is not None and hasattr(usage, 'to_dict') else usage,
                )

            services.check()
            query_msg = user_msg if attempt == 0 else (
                f'Your previous JSON failed validation: {last_err}\n'
                f'Repair ONLY the invalid fields using exact path/citation_id pairs from citation_map:\n'
                + json.dumps(citation_map, ensure_ascii=False)
                + '\nOriginal prompt:\n' + user_msg[:24000]
            )
            services.record('request', id=attempt_id, role='organizer', model=getattr(self.config, 'model', ''))
            services.observe('model')
            raw = await self.complete(system, query_msg, signal=services.signal, on_response=_retain)
            text = captured.get('text') or (raw if isinstance(raw, str) else getattr(raw, 'text', str(raw))) or ''
            ref = self.artifacts.put(text.encode('utf-8'))
            services.record('organization-response', role='organizer', artifact_id=ref)
            try:
                parsed = _extract_json_object(text)
                accepted, source_rows = accept(parsed)
                break
            except (ValueError, KeyError, TypeError) as exc:
                last_err = exc

        if accepted is None:
            raise ValueError(f'contrastive organizer failed after 2 attempts: {last_err}')

        packet['contrastive_dossier'] = {
            'lossless': is_lossless,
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
            **publish_investigation(accepted, workspace, request.records),
            'batch.json': batch,
            'guide.json': accepted,
            'contrastive-dossier.json': dossier,
            'reflection-packet.json': {**packet, 'group_findings': accepted['findings']},
            'parts.json': {'parts': [], 'scope': 'Single-shot contrastive dossier; no subagent parts.'},
            'sources.json': {'sources': source_rows, 'scope': 'Attributable deterministic slices.'},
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
        services.record('organization-result', identity=view.identity, instructions_id=view.instructions_id)
        return view
