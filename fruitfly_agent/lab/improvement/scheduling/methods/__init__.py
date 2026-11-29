"""Mutually exclusive multi-group optimization schedulers (Strategy A / B)."""
from . import sequential_stratum, parallel_tournament

__all__ = ['parallel_tournament', 'sequential_stratum']
