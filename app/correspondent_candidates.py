"""Weiterleitung auf `masterdata_candidates` (alter Name, bleibt für bestehende Importe)."""

from .masterdata_candidates import (
    SIMILARITY_MIN,
    CandidateGroup,
    CorrEntry,
    combine,
    find_groups,
    normalize_name,
    sort_groups,
)

__all__ = [
    "SIMILARITY_MIN",
    "CandidateGroup",
    "CorrEntry",
    "combine",
    "find_groups",
    "normalize_name",
    "sort_groups",
]
