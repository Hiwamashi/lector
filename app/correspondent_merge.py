"""Weiterleitung auf `masterdata_merge` (alter Name, bleibt für bestehende Importe).

CorrespondentMergeService ist derselbe Dienst wie MasterdataMergeService; ohne Angabe einer Art
arbeitet er mit Korrespondenten.
"""

from __future__ import annotations

from .masterdata_merge import (
    STALE_ERROR,
    SUPERUSER_MESSAGE,
    CandidateRun,
    MasterdataMergeService,
    MergeEntry,
    MergeError,
    MergePreview,
    PreviewEntry,
    UndoResult,
    correspondent_group_key,
    rule_text,
)

CorrespondentMergeService = MasterdataMergeService

__all__ = [
    "STALE_ERROR",
    "SUPERUSER_MESSAGE",
    "CandidateRun",
    "CorrespondentMergeService",
    "MergeEntry",
    "MergeError",
    "MergePreview",
    "PreviewEntry",
    "UndoResult",
    "correspondent_group_key",
    "rule_text",
]
