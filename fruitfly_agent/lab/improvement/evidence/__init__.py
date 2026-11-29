"""Detached evidence workspaces with explicit read and candidate-write grants."""
from __future__ import annotations

from dataclasses import asdict, replace
import hashlib
from typing import Any
from .access import EvidenceAccess
from .source_units import SourceUnit, read_source_unit

from fruitfly_agent.improvement.contracts.components import ComponentFile, HarnessSnapshot
from fruitfly_agent.improvement.contracts.validation import relative_path
from fruitfly_agent.improvement.contracts.versions import canonical_json, require_hash


class MemoryArtifacts:
    """An embedding/test artifact capability; hosts supply durable storage."""
    def __init__(self):
        self.values = {}

    def put(self, content):
        if not isinstance(content, bytes):
            raise TypeError('artifact content must be bytes')
        reference = 'sha256:' + hashlib.sha256(content).hexdigest()
        self.values[reference] = content
        return reference

    def read(self, reference):
        require_hash(reference)
        content = self.values[reference]
        if 'sha256:' + hashlib.sha256(content).hexdigest() != reference:
            raise ValueError('evidence content changed')
        return content


class EvidenceWorkspace:
    """Files are copies. Only component-owned `harness/ID/` paths can mutate.

    This is a tool capability boundary, not an OS sandbox for trusted Python.
    Large text is paginated; binary originals remain available as bytes.
    """
    source_spans: dict[tuple[str, str], dict[str, Any]]

    def __init__(self, *, baseline, files, writable_ids, record=None, max_bytes=2_000_000, access=None):
        self.baseline, self.files = baseline, dict(files)
        self.writable_ids = frozenset(writable_ids)
        self.max_bytes = max_bytes
        self.provided_ids = set()
        self.provided_paths = {}
        self.delegated_paths = {}
        self.retained_parts = {}
        self.access = access or EvidenceAccess(record=record)
        self.record = record or (lambda event, **fields: None)
        if self.writable_ids - {c.component_id for c in baseline.components}:
            raise ValueError('workspace scope contains an unregistered component')
        for path, content in self.files.items():
            relative_path(path)
            if not isinstance(content, bytes):
                raise TypeError('workspace files must be bytes')
        for component in baseline.components:
            for file in component.files:
                self.files[f'harness/{component.component_id}/{file.path}'] = file.text.encode('utf-8')
        if sum(map(len, self.files.values())) > max_bytes:
            raise ValueError('complete evidence workspace exceeds its byte allocation')

    @classmethod
    def build(cls, request, artifacts, *, record=None):
        from fruitfly_agent.improvement.contracts.editing import ResearchProposalRequest
        if isinstance(request, ResearchProposalRequest):
            from .research import build_workspace
            return build_workspace(request, artifacts, record=record)
        from fruitfly_agent.improvement.contracts.editing import TaskSetProposalRequest
        if isinstance(request, TaskSetProposalRequest):
            from .task_sets import build_workspace
            return build_workspace(request, artifacts, record=record)
        task, baseline = request.task, request.baseline
        files = {'context/task.md': task.instruction.encode('utf-8'),
                 'context/edit-grants.json': canonical_json({'component_ids': request.plan.component_ids,
                     'options': request.plan.component_options}).encode('utf-8')}
        references = {}
        for resource in getattr(request, 'context', ()):
            references['context/extensions/' + resource.path] = resource.artifact_id
        for resource in task.inputs:
            references['context/inputs/' + resource.path] = resource.artifact_id
        rows = []
        for execution in request.records:
            # Measurement and verifier objects are deliberately not workspace inputs.
            rows.append(asdict(execution))
            files[f'context/executions/{execution.run_id}/output.txt'] = execution.output.encode('utf-8')
            for resource in execution.artifacts:
                references[f'context/executions/{execution.run_id}/' + resource.path] = resource.artifact_id
        files['context/executions.json'] = canonical_json(rows).encode('utf-8')
        for entry in request.experience:
            prefix = 'context/library/' + entry.entry_id
            files[prefix + '/EXPERIENCE.json'] = canonical_json(asdict(entry)).encode('utf-8')
        for index, candidate in enumerate(getattr(request, 'candidates', getattr(request, 'history', ()))):
            files[f'context/candidates/{index}/manifest.json'] = canonical_json({
                'candidate_id': candidate.candidate_id, 'base': candidate.base.to_dict(),
                'harness': candidate.harness.to_dict(), 'reasons': [asdict(r) for r in candidate.reasons]}).encode('utf-8')
            for component in candidate.harness.components:
                for file in component.files:
                    files[f'context/candidates/{index}/{component.component_id}/{file.path}'] = file.text.encode('utf-8')
        if getattr(request, 'feedback', ()):
            files['context/measurements.json'] = canonical_json([asdict(m) for m in request.feedback]).encode('utf-8')
        files['INDEX.json'] = canonical_json({'files': sorted(files),
            'reference_count': len(references), 'navigation': 'Use catalog prefixes for paged original resources.',
            'components': [{'component_id': c.component_id, 'role': c.role, 'kind': c.kind} for c in baseline.components],
            'writable_components': request.plan.component_ids}).encode('utf-8')
        from .resources import ReferenceWorkspace
        return ReferenceWorkspace(artifacts=artifacts, references=references, baseline=baseline,
            files=files, writable_ids=request.plan.component_ids, record=record,
            access=EvidenceAccess((r.run_id for r in request.records), record=record))

    def repair_view(self, response, reason, evidence_ids):
        files = {'context/submission.txt': response.encode('utf-8')[:120000],
                 'context/repair.json': canonical_json({'error': reason, 'evidence_ids': sorted(evidence_ids),
                     'writable_components': sorted(self.writable_ids)}).encode('utf-8')}
        # Retain the exact authorized context and owner descriptions. Repair must
        # not turn unread observations into unavailable evidence.
        files.update({path: data for path, data in self.files.items() if path.startswith('context/')
            and path not in files})
        parameters = dict(baseline=self.baseline, files=files,
            writable_ids=self.writable_ids, record=self.record, max_bytes=self.max_bytes, access=self.access)
        from .resources import ReferenceWorkspace
        repair: EvidenceWorkspace
        if isinstance(self, ReferenceWorkspace):
            repair = ReferenceWorkspace(artifacts=self.artifacts, references=self.references, **parameters)
        else:
            repair = EvidenceWorkspace(**parameters)
        repair.retained_parts = dict(self.retained_parts)
        repair.source_spans = dict(getattr(self, 'source_spans', {}))
        repair.delegated_paths = {path: set(ids) for path, ids in self.delegated_paths.items()}
        repair.provided_ids = set(self.provided_ids)
        repair.provided_paths = {path: set(ids) for path, ids in self.provided_paths.items()}
        repair.files = {p: data for p, data in repair.files.items() if not p.startswith('harness/')}
        repair.files.update({p: data for p, data in self.files.items() if p.startswith('harness/')})
        return repair

    def eligible_paths(self, path):
        return self.provided_paths.get(path, set()) | self.delegated_paths.get(path, set())

    @property
    def eligible_ids(self):
        return self.provided_ids | {citation for values in self.delegated_paths.values() for citation in values}

    def paths(self):
        return tuple(sorted(self.files))

    def read(self, path):
        relative_path(path)
        if path not in self.files:
            raise ValueError('file is outside the evidence grant')
        data = self.files[path]
        self.record('evidence-host-read', path=path, artifact_id='sha256:' + hashlib.sha256(data).hexdigest())
        return data

    def _write_path(self, path):
        relative_path(path)
        parts = path.split('/')
        if len(parts) < 3 or parts[0] != 'harness' or parts[1] not in self.writable_ids:
            raise ValueError('only declared candidate components may be edited; use list_targets to discover candidate_files under harness/<component_id>/, then read the existing file before writing')

    def write(self, path, text):
        self._write_path(path)
        if not isinstance(text, str):
            raise TypeError('component source must be text')
        data = text.encode('utf-8')
        if sum(map(len, self.files.values())) - len(self.files.get(path, b'')) + len(data) > self.max_bytes:
            raise ValueError('editor workspace byte allocation exhausted')
        self.files[path] = data
        self.retain_draft()
        self.record('editor-write', path=path, bytes=len(data))

    def delete(self, path):
        self._write_path(path)
        if path not in self.files:
            raise ValueError('candidate file does not exist')
        del self.files[path]
        self.retain_draft()
        self.record('editor-delete', path=path)

    def retain_draft(self):
        artifacts = getattr(self, 'artifacts', None)
        if artifacts is None:
            return
        value = {'baseline_id': self.baseline.snapshot_id, 'harness': self.collect().to_dict(),
            'writable_components': sorted(self.writable_ids),
            'sources': list(getattr(self, 'source_spans', {}).values()),
            'scope': 'Unsubmitted draft; current grants and original evidence must be revalidated before use.'}
        reference = artifacts.put(canonical_json(value).encode())
        self.record('editor-draft-retained', artifact_id=reference, baseline_id=self.baseline.snapshot_id)

    def collect(self):
        components = []
        for component in self.baseline.components:
            prefix = f'harness/{component.component_id}/'
            files = tuple(ComponentFile(path[len(prefix):], value.decode('utf-8'))
                          for path, value in self.files.items() if path.startswith(prefix))
            components.append(replace(component, files=files))
        return HarnessSnapshot(tuple(components))


__all__ = ['EvidenceWorkspace', 'MemoryArtifacts', 'SourceUnit', 'read_source_unit']
