"""Domain-agnostic causal-contrastive trajectory batching."""
from .algorithm import plan_causal_contrastive
from .features import CAUSAL_CLUSTERS, extract_causal_digest, extract_record_reward, reward_stratum
from .profiler import (
    CHECKPOINT_KIND,
    PROFILE_KIND,
    PROTOCOL_ID,
    CausalContrastiveProfiler,
    offline_causal_profiles,
    validate_causal_profiles,
)

__all__ = [
    'CAUSAL_CLUSTERS',
    'CHECKPOINT_KIND',
    'PROFILE_KIND',
    'PROTOCOL_ID',
    'CausalContrastiveProfiler',
    'extract_causal_digest',
    'extract_record_reward',
    'offline_causal_profiles',
    'plan_causal_contrastive',
    'reward_stratum',
    'validate_causal_profiles',
]
