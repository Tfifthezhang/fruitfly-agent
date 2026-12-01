"""4-stage contrastive trajectory batching method."""
from .algorithm import plan_stage_contrastive
from .digest import STAGES, VALID_STAGES, classify_outcome, extract_digest_for_pool
from .profiler import (
    CHECKPOINT_KIND,
    PROFILE_KIND,
    StageContrastiveProfiler,
    offline_stage_profiles,
    parse_stage_reply,
    validate_stage_profiles,
)

__all__ = [
    'CHECKPOINT_KIND',
    'PROFILE_KIND',
    'STAGES',
    'StageContrastiveProfiler',
    'VALID_STAGES',
    'classify_outcome',
    'extract_digest_for_pool',
    'offline_stage_profiles',
    'parse_stage_reply',
    'plan_stage_contrastive',
    'validate_stage_profiles',
]
