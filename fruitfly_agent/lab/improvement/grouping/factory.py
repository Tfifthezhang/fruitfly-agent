"""Resolve one method's compatible profiling, validation and planning operations."""
from dataclasses import dataclass
from typing import Callable

from .methods.text import select as select_text
from .registration import METHODS, RESEARCH_METHODS


def needs_model_profiling(settings, context=()):
    """Share the active method's role requirement between preview and execution."""
    if settings['method'] not in RESEARCH_METHODS or settings['profile_mode'] != 'model':
        return False
    policy = contrastive_method(settings['method'])
    return not any(isinstance(row, dict) and row.get('kind') == policy.profile_kind for row in context)


@dataclass(frozen=True)
class ContrastiveMethod:
    profile_kind: str
    checkpoint_kind: str
    profiler: type
    offline: Callable
    validate: Callable
    plan: Callable
    scope: str


def contrastive_method(method):
    if method == 'causal_contrastive':
        from .methods import causal_contrastive as causal
        return ContrastiveMethod(causal.PROFILE_KIND, causal.CHECKPOINT_KIND,
            causal.CausalContrastiveProfiler, causal.offline_causal_profiles,
            causal.validate_causal_profiles, causal.plan_causal_contrastive,
            'domain-agnostic causal version-space signatures; causal efficacy requires downstream verification')
    if method == 'coding_causal_contrastive':
        from .methods import coding_causal_contrastive as coding
        return ContrastiveMethod(coding.PROFILE_KIND, coding.CHECKPOINT_KIND,
            coding.StageContrastiveProfiler, coding.offline_stage_profiles,
            coding.validate_stage_profiles, coding.plan_stage_contrastive,
            '4-stage observable trajectory signatures; causal efficacy requires downstream verification')
    return None


def create_profiler(config, artifacts, *, instruction, settings, identity, sessions=None, on_interrupt=None):
    policy = contrastive_method(settings['method'])
    if policy is None:
        raise ValueError('only contrastive grouping methods support model profiling')
    return policy.profiler(config, artifacts, instruction=instruction, settings=settings,
                           identity=identity, sessions=sessions, on_interrupt=on_interrupt)


def select_tasks(tasks, members, position, settings, features):
    method = settings['method']
    if method in METHODS:
        selected = METHODS[method](tasks, members, position, settings['batch_size'], settings['seed'])
        return selected if method == 'fixed' else dict.fromkeys(selected)
    if members is not None or features is None or set(features) != set(tasks):
        raise ValueError('text grouping requires a feature table for the exact pool')
    return dict.fromkeys(select_text(tasks, features, method=method, position=position,
                                     size=settings['batch_size'], seed=settings['seed']))
