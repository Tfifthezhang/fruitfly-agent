"""Lightweight contrastive organizer for grouped batches."""
from .algorithm import ContrastiveOrganizer
from .extractor import build_contrastive_dossier

__all__ = ['ContrastiveOrganizer', 'build_contrastive_dossier']
