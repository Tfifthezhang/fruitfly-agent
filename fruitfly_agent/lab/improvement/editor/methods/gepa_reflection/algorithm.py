"""Reflective text proposal across any authorized text surfaces and metadata completion."""
import json
from dataclasses import asdict
import re
from typing import Any
from uuid import uuid4

import yaml

from fruitfly_agent.core.data_model import ProviderView, UserMessage
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from fruitfly_agent.lab.context_manager.measurement.budget import MeasurementService
from fruitfly_agent.runtime_spec.documents import parameter_default

from ...schema import SUBMISSION
from ...submission import submission
from ....evidence import EvidenceWorkspace
from ....evidence.completion import model_completion
from . import compat
from .dataset import dataset


def _is_text_field(field: str) -> bool:
    return field.startswith('parameters.instructions.') or field == 'parameters.content.documents'


def _extract_json_obj(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r'```(?:json)?\s*(\{.*\})\s*```', cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start, end = cleaned.find('{'), cleaned.rfind('}')
        if start != -1 and end > start:
            cleaned = cleaned[start:end + 1]
    obj = json.loads(cleaned)
    if not isinstance(obj, dict):
        raise ValueError('GEPA JSON output must be an object')
    return obj


def _collect_text_slots(workspace: EvidenceWorkspace, plan) -> list[dict[str, Any]]:
    slots: list[dict[str, Any]] = []
    for cid in plan.component_ids:
        options = plan.component_options.get(cid, {})
        fields = [f for f in options.get('editable_fields', ()) if _is_text_field(f)]
        if not fields:
            continue
        path = f'harness/{cid}/parameters.yaml'
        try:
            doc = yaml.safe_load(workspace.read(path).decode('utf-8'))
        except (ValueError, KeyError, UnicodeError):
            continue
        if not isinstance(doc, dict):
            continue
        params = doc.get('parameters') or {}
        for field in fields:
            if field.startswith('parameters.instructions.'):
                key = field.split('.', 2)[2]
                val = (params.get('instructions') or {}).get(key)
                if isinstance(val, str):
                    slots.append({
                        'component_id': cid, 'field': field, 'entry_id': None, 'sub_field': None,
                        'path': path, 'text': val,
                    })
            elif field == 'parameters.content.documents':
                raw_docs = (params.get('content') or {}).get('documents')
                if not isinstance(raw_docs, str) or not raw_docs.strip():
                    continue
                try:
                    entries = json.loads(raw_docs)
                except ValueError:
                    continue
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if not isinstance(entry, dict) or entry.get('disabled'):
                        continue
                    eid = entry.get('id')
                    if not isinstance(eid, str) or not eid:
                        continue
                    for sub in ('description', 'body'):
                        val = entry.get(sub)
                        if isinstance(val, str):
                            slots.append({
                                'component_id': cid, 'field': field, 'entry_id': eid, 'sub_field': sub,
                                'path': path, 'text': val,
                            })
    return slots


def _write_text_slot(workspace: EvidenceWorkspace, slot: dict[str, Any], revised: str) -> None:
    path = slot['path']
    doc = yaml.safe_load(workspace.read(path).decode('utf-8'))
    if slot['field'].startswith('parameters.instructions.'):
        key = slot['field'].split('.', 2)[2]
        doc['parameters']['instructions'][key] = revised
    elif slot['field'] == 'parameters.content.documents':
        entries = json.loads(doc['parameters']['content']['documents'])
        for entry in entries:
            if isinstance(entry, dict) and entry.get('id') == slot['entry_id']:
                entry[slot['sub_field']] = revised
                break
        doc['parameters']['content']['documents'] = canonical_json(entries)
    workspace.write(path, yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))


class GEPAReflectionEditor:
    implementation_id = 'gepa-reflection-v1'

    def __init__(self, config, artifacts, components, *, sessions=None):
        self.adapter = compat.signature()
        self.config, self.artifacts, self.components = config, artifacts, components
        self.template = parameter_default(__package__, 'defaults.yaml', 'instructions.template')
        self.attribution = parameter_default(__package__, 'defaults.yaml', 'instructions.attribution')
        self.selection = parameter_default(__package__, 'defaults.yaml', 'instructions.selection')
        self.identity = {'method': self.implementation_id, 'package': 'gepa==' + compat.PINNED_VERSION,
                         'template': content_hash(self.template),
                         'attribution': content_hash(self.attribution),
                         'selection': content_hash(self.selection)}
        self.complete = model_completion(config)
        self.measurement = MeasurementService()
        self.sessions = sessions

    async def edit(self, stage, request, services):
        return await services.operation(self._edit(request, services), stage='editor')

    async def _edit(self, request, services):
        if self.sessions is None:
            return await self._propose(request, services, self.config.session)
        async with self.sessions(services=services) as transcript:
            return await self._propose(request, services, transcript)

    async def _propose(self, request, services, transcript):
        self.admit(request.plan)
        workspace = EvidenceWorkspace.build(request, self.artifacts, record=services.record)
        slots = _collect_text_slots(workspace, request.plan)
        if not slots:
            raise ValueError('GEPA reflection found no readable authorized text slots')

        packet, examples, supplied = dataset(request, self.artifacts)
        if len(slots) == 1:
            selected_slots = slots
        else:
            catalog_view = [
                {
                    'component_id': s['component_id'],
                    'field': s['field'],
                    'entry_id': s['entry_id'],
                    'sub_field': s['sub_field'],
                    'preview': s['text'][:240],
                }
                for s in slots
            ]
            sel_prompt = canonical_json({'authorized_text_slots': catalog_view, 'examples': examples})
            sel_raw = await self._request('select', sel_prompt, packet, services, transcript)
            sel_obj = _extract_json_obj(sel_raw)
            raw_selected = sel_obj.get('selected')
            chosen_specs = raw_selected if isinstance(raw_selected, list) else []
            selected_slots = []
            for spec in chosen_specs[:2]:
                if not isinstance(spec, dict):
                    continue
                match = next((
                    s for s in slots
                    if s['component_id'] == spec.get('component_id')
                    and s['field'] == spec.get('field')
                    and s['entry_id'] == spec.get('entry_id')
                    and s['sub_field'] == spec.get('sub_field')
                ), None)
                if match is not None and match not in selected_slots:
                    selected_slots.append(match)
            if not selected_slots:
                selected_slots = [slots[0]]

        originals: dict[str, str] = {}
        edits_summary: list[dict[str, Any]] = []
        for slot in selected_slots:
            path = slot['path']
            if path not in originals:
                originals[path] = workspace.read(path).decode('utf-8')
            before = slot['text']
            prompt = compat.render(self.adapter, before, examples, self.template)
            response = await self._request('text', prompt, packet, services, transcript)
            revised = compat.parse(self.adapter, response)
            draft = self.artifacts.put(revised.encode())
            services.record('gepa-draft', artifact_id=draft, packet_id=packet.artifact_id,
                            component_id=slot['component_id'], field=slot['field'])
            if revised != before:
                _write_text_slot(workspace, slot, revised)
                edits_summary.append({
                    'component_id': slot['component_id'],
                    'field': slot['field'],
                    'entry_id': slot['entry_id'],
                    'sub_field': slot['sub_field'],
                    'instruction_before': before,
                    'frozen_instruction': revised,
                })

        metadata: dict[str, Any]
        if not edits_summary:
            metadata = {'reasons': [], 'decision': {'kind': 'retain_baseline',
                'explanation': 'The proposed instructions match the authorized baseline.',
                'baseline_applicability': 'Compared with the exact supplied instructions.'}}
        else:
            self.components.validate(workspace.collect())
            attribution = canonical_json({'edits': edits_summary, 'examples': examples, 'submission_schema': SUBMISSION})
            metadata = _extract_json_obj(await self._request('attribution', attribution, packet, services, transcript))
            if not isinstance(metadata, dict) or not isinstance(metadata.get('decision'), dict):
                raise ValueError('GEPA attribution requires an explicit proposal decision')
            if metadata['decision'].get('kind') != 'candidate':
                for path, original in originals.items():
                    workspace.files[path] = original.encode('utf-8')
        for run_id, example in supplied.items():
            workspace.access.provided('context/executions/' + run_id + '/reflection-example.json', example)
        candidate = submission(metadata, workspace, request, self.components)
        services.retain_proposal_decision(workspace.proposal_decision)
        return candidate

    @staticmethod
    def admit(plan):
        if not getattr(plan, 'component_ids', ()):
            raise ValueError('GEPA reflection requires at least one authorized component')
        text_fields: list[str] = []
        for cid in plan.component_ids:
            options = plan.component_options.get(cid, {})
            text_fields.extend(f for f in options.get('editable_fields', ()) if _is_text_field(f))
        if not text_fields:
            raise ValueError('GEPA reflection requires at least one authorized text instruction field')

    async def _request(self, phase, prompt, packet, services, transcript):
        services.check()
        if phase == 'attribution':
            system = self.attribution
        elif phase == 'select':
            system = self.selection
        else:
            system = 'Use the supplied reflection instructions.'
        message = UserMessage(content=prompt)
        view = ProviderView(system, [message], [], self.config.model, self.config.max_tokens)
        estimate = await self.measurement.measure(view, self.config.provider, signal=services.signal)
        if not estimate.fits(self.config.context_window):
            raise ValueError('gepa_packet_space: fixed packet and output reserve exceed the editor context')
        reference = self.artifacts.put(canonical_json({'system': system, 'prompt': prompt}).encode())
        attempt = uuid4().hex
        services.record('request', id=attempt, model=self.config.model, phase=phase,
                        packet_id=packet.artifact_id, artifact_id=reference, measurement=asdict(estimate))
        if transcript is not None:
            transcript.append('meta', {'kind': 'completion-request', 'request_id': attempt, 'phase': phase,
                                       'request_artifact_id': reference}, sync=True)
            transcript.append('message', {'message': message.to_dict()}, sync=True)
        services.observe('model')
        def retain(result):
            if transcript is not None:
                transcript.append('message', {'message': result.to_dict()}, sync=True)
            services.record('response', attempt_id=attempt, phase=phase,
                            artifact_id=self.artifacts.put(result.text.encode()),
                            status='completed' if result.stop_reason == 'stop' else 'interrupted',
                            usage=result.usage.to_dict() if result.usage else None)
        response = await self.complete(system, prompt, signal=services.signal, on_response=retain)
        services.check()
        return response
