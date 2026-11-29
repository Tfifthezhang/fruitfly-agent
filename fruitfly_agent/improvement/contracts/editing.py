"""Public editing contracts; no external effects."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Protocol
from fruitfly_agent.improvement.contracts.validation import identifier, relative_path, bounded
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash, require_hash
import asyncio
from typing import Any, Awaitable, Literal, runtime_checkable, TYPE_CHECKING
from fruitfly_agent.improvement.contracts.tasks import TaskMaterial, ArtifactAccess, Resource
from fruitfly_agent.improvement.contracts.components import HarnessSnapshot
from fruitfly_agent.improvement.contracts.candidates import CandidateBundle
from fruitfly_agent.improvement.contracts.plans import RunPlan, ExperienceEntry
from fruitfly_agent.improvement.contracts.execution import ExecutionRecord
from fruitfly_agent.improvement.contracts.assessment import Measurement
from fruitfly_agent.improvement.contracts.task_sets import TaskEntry
from fruitfly_agent.improvement.contracts.evaluation import CandidateEvaluation
if TYPE_CHECKING:
    from fruitfly_agent.improvement.contracts.pipeline import ImprovementOutcome

@dataclass(frozen=True)
class ProposalRequest:
    plan: RunPlan
    task: TaskMaterial
    baseline: HarnessSnapshot
    records: tuple[ExecutionRecord, ...]
    scope: str
    index: int
    experience: tuple[ExperienceEntry, ...] = ()
    feedback: tuple[Measurement, ...] = ()
    history: tuple[CandidateBundle, ...] = ()
    context: tuple[Resource, ...] = ()


@dataclass(frozen=True)
class TaskSetProposalRequest:
    plan: RunPlan
    task_set_id: str
    tasks: tuple[TaskEntry, ...]
    baseline: HarnessSnapshot
    evaluations: tuple[CandidateEvaluation, ...]
    scope: str
    index: int
    history: tuple[CandidateBundle, ...] = ()
    experience: tuple[ExperienceEntry, ...] = ()
    context: tuple[Resource, ...] = ()

    @property
    def records(self):
        return tuple(t.record for e in self.evaluations for t in e.trials if t.record is not None)


@dataclass(frozen=True)
class ProposalDecision:
    kind: str
    explanation: str
    baseline_applicability: str
    issues: tuple[dict, ...] = ()
    required_materials: tuple[str, ...] = ()
    hypotheses: tuple[dict, ...] = ()

    def __post_init__(self):
        if self.kind not in {'candidate', 'retain_baseline', 'needs_evidence'}:
            raise ValueError('invalid proposal decision kind')
        bounded(self.explanation, 4000)
        bounded(self.baseline_applicability, 4000)
        object.__setattr__(self, 'issues', tuple(self.issues))
        object.__setattr__(self, 'required_materials', tuple(self.required_materials))
        seen = set()
        for issue in self.issues:
            if (not isinstance(issue, dict) or set(issue) != {'issue_id', 'disposition', 'explanation'}
                    or issue['disposition'] not in {'selected', 'rejected', 'deferred'}):
                raise ValueError('invalid issue decision')
            bounded(issue['issue_id'], 2000); bounded(issue['explanation'], 4000)
            if issue['issue_id'] in seen:
                raise ValueError('duplicate issue decision')
            seen.add(issue['issue_id'])
        object.__setattr__(self, 'hypotheses', tuple(self.hypotheses))
        for hypothesis in self.hypotheses:
            if (not isinstance(hypothesis, dict) or set(hypothesis) != {
                    'component_id', 'trigger', 'change', 'prediction', 'refutation', 'regression_checks'}):
                raise ValueError('invalid candidate hypothesis')
            identifier(hypothesis['component_id'])
            for key in ('trigger', 'change', 'prediction', 'refutation'):
                bounded(hypothesis[key], 4000)
            checks = hypothesis['regression_checks']
            if not isinstance(checks, (list, tuple)) or not checks:
                raise ValueError('hypothesis requires regression checks')
            for check in checks:
                bounded(check, 4000)
        for path in self.required_materials:
            relative_path(path)
        if self.kind == 'needs_evidence' and not self.required_materials:
            raise ValueError('needs_evidence requires explicit material requests')


@dataclass(frozen=True)
class ProposalResult:
    candidates: tuple[CandidateBundle, ...] = ()
    stop: bool = False
    decision: ProposalDecision | None = None

    def __post_init__(self):
        object.__setattr__(self, 'candidates', tuple(self.candidates))
        if len(self.candidates) > 1 or type(self.stop) is not bool or any(not isinstance(c, CandidateBundle) for c in self.candidates):
            raise ValueError('a proposal batch needs at most one candidate and an explicit stop flag')
        if self.decision is not None:
            if not isinstance(self.decision, ProposalDecision):
                raise TypeError('proposal decision must use its public contract')
            if (self.decision.kind == 'candidate') != bool(self.candidates):
                raise ValueError('proposal decision differs from candidate presence')


@dataclass(frozen=True)
class ResearchProposalRequest:
    """Retained observations directly, without synthetic scores or search trials."""
    plan: RunPlan
    tasks: tuple[TaskMaterial, ...]
    baseline: HarnessSnapshot
    records: tuple[ExecutionRecord, ...]
    context: tuple[Resource, ...] = ()




class GenerationServices(Protocol):
    @property
    def proposal_decision(self) -> ProposalDecision | None: ...
    def check(self) -> None: ...
    def record(self, event: str, **fields: object) -> None: ...
    async def edit(self, stage: str, request: ProposalRequest) -> CandidateBundle: ...
    async def complete(self, system: str, prompt: str) -> str: ...


class JobServices(GenerationServices, Protocol):
    """Execution/editor host ports; generators receive the narrower service view."""
    plan: RunPlan
    signal: asyncio.Event
    def retain_proposal_decision(self, decision: ProposalDecision) -> None: ...
    def observe(self, kind: str, amount: int = 1) -> None: ...
    async def operation(self, awaitable: Awaitable[Any]) -> Any: ...
    def own(self, resource: Any) -> Any: ...


class JobResource(Protocol):
    """Optional per-job factory product lifecycle; borrowed ports are not closed."""
    async def aclose(self) -> None: ...


class EditorWorkspace(Protocol):
    def paths(self) -> tuple[str, ...]: ...
    def read(self, path: str) -> bytes: ...
    def write(self, path: str, text: str) -> None: ...
    def delete(self, path: str) -> None: ...


class InspectionInstructions(Protocol):
    select: str
    reflect: str


@runtime_checkable
class EvidenceInspector(Protocol):
    artifacts: ArtifactAccess
    instructions: InspectionInstructions
    async def session(self, mission: str, workspace: EditorWorkspace, services: JobServices,
                      *, writable: bool = False) -> str: ...


class CandidateGenerator(Protocol):
    generator_id: str
    required_capabilities: frozenset[str]
    async def propose(self, request: ProposalRequest, services: GenerationServices) -> ProposalResult: ...


class TaskSetCandidateGenerator(Protocol):
    generator_id: str
    required_capabilities: frozenset[str]
    supports_task_sets: bool
    async def propose(self, request: TaskSetProposalRequest, services: GenerationServices) -> ProposalResult: ...


@dataclass(frozen=True)
class GeneratorDefinition:
    generator_id: str
    implementation_id: str
    label: str
    required_capabilities: frozenset[str] = frozenset()
    supports_task_sets: bool = False

    def __post_init__(self):
        identifier(self.generator_id)
        identifier(self.implementation_id)
        if type(self.supports_task_sets) is not bool:
            raise ValueError('task-set generator capability must be boolean')
        bounded(self.label, 200)
        object.__setattr__(self, 'required_capabilities', frozenset(self.required_capabilities))




class Reflector(Protocol):
    async def reflect(self, outcome: ImprovementOutcome) -> tuple[ExperienceEntry, ...]: ...


class ExperienceRepository(Protocol):
    def snapshot(self) -> tuple[ExperienceEntry, ...]: ...
    def commit(self, entries: tuple[ExperienceEntry, ...], *, expected_snapshot: str) -> str: ...


class EditorSession(Protocol):
    implementation_id: str
    async def edit(self, stage: str, request: ProposalRequest,
                   services: JobServices) -> CandidateBundle: ...

