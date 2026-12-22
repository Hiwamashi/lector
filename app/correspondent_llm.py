"""Weiterleitung auf `masterdata_llm` (alter Name, bleibt für bestehende Importe)."""

from __future__ import annotations

import httpx

from .masterdata_llm import MAX_ENTRIES, MasterdataRater, MasterdataRaterError

# Gleiche Klasse unter dem alten Namen, damit `except CorrespondentRaterError` weiter greift.
CorrespondentRaterError = MasterdataRaterError

__all__ = ["MAX_ENTRIES", "CorrespondentRater", "CorrespondentRaterError"]


class CorrespondentRater(MasterdataRater):
    """KI-Bewertung für Korrespondenten (Art `correspondent`, Signatur wie bisher)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 60.0,
    ) -> None:
        super().__init__(api_key, model, transport, timeout, kind="correspondent")
