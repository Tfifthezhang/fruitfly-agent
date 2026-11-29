"""Immutable contracts for multi-group generation scheduling."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class SelectedGroup:
    position: int
    stage: str
    score: float
    template_complete: bool
    run_ids: tuple[str, ...]
    support_run_ids: tuple[str, ...]
    rationale: str


@dataclass(frozen=True)
class ScheduleDecision:
    method: str
    generation: int
    selections: tuple[SelectedGroup, ...]
    stage_scores: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CandidateOutcome:
    position: int
    stage: str
    candidate_id: str | None
    fixes: int
    regressions: int
    net_gain: float
    admissible: bool
    run_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScheduleState:
    generation: int = 0
    stage_attempts: dict[str, int] = field(default_factory=dict)
    stage_acceptances: dict[str, int] = field(default_factory=dict)
    stage_rejections: dict[str, int] = field(default_factory=dict)
    stage_consecutive_failures: dict[str, int] = field(default_factory=dict)
    consumed_run_ids: tuple[str, ...] = ()
    history: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'ScheduleState':
        return cls(
            generation=int(data.get('generation', 0)),
            stage_attempts=dict(data.get('stage_attempts', {})),
            stage_acceptances=dict(data.get('stage_acceptances', {})),
            stage_rejections=dict(data.get('stage_rejections', {})),
            stage_consecutive_failures=dict(data.get('stage_consecutive_failures', {})),
            consumed_run_ids=tuple(data.get('consumed_run_ids', ())),
            history=tuple(data.get('history', ())),
        )
