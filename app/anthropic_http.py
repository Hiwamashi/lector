"""Gemeinsamer HTTP-Teil der Anthropic-Messages-API (Client, Wiederholungen mit Backoff).

Von `recipient_llm.py` und `correspondent_llm.py` genutzt. Prompt, Tool und Auswertung der
Antwort bleiben in den jeweiligen Modulen; hier liegt nur, was beide gleich brauchen.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

log = logging.getLogger("lector.anthropic_http")

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"

# Anthropic drosselt bei Stoßlast (429) und meldet Überlast als 529. Ein Batch über
# hunderte Dokumente läuft ohne Wiederholung sonst reihenweise ins Leere.
MAX_ATTEMPTS = 3
BACKOFF_BASE = 1.0
RETRY_STATUS = frozenset({429, 529})
# Deckel für ein vom Server vorgegebenes retry-after (z.B. "retry-after: 600"): Ohne
# Obergrenze hängt der Batch-Lauf minutenlang in einem einzigen Dokument fest, und
# "Abbrechen" bleibt so lange wirkungslos, obwohl die Oberfläche "läuft" anzeigt.
MAX_RETRY_AFTER = 60.0


class AnthropicHttpError(RuntimeError):
    """Der Aufruf ist nach allen Wiederholungen oder wegen eines Clientfehlers gescheitert."""


def make_client(
    api_key: str, timeout: float, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="https://api.anthropic.com",
        headers={
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
        timeout=timeout,
        transport=transport,
    )


def retry_delay(attempt: int, resp: httpx.Response | None) -> float:
    """Wartezeit vor dem nächsten Versuch; ein retry-after des Servers hat Vorrang."""
    if resp is not None:
        header = resp.headers.get("retry-after")
        if header:
            try:
                return max(0.0, min(float(header), MAX_RETRY_AFTER))
            except ValueError:
                pass
    return BACKOFF_BASE * (2**attempt)


async def post_with_retry(client: httpx.AsyncClient, payload: dict) -> httpx.Response:
    """Sendet die Anfrage und wiederholt sie bei Drosselung, Überlast oder Timeout."""
    detail = "unbekannt"
    for attempt in range(MAX_ATTEMPTS):
        resp: httpx.Response | None = None
        try:
            resp = await client.post("/v1/messages", json=payload)
        except httpx.TimeoutException as exc:
            detail = f"Zeitüberschreitung ({exc})"
        else:
            if resp.status_code < 400:
                return resp
            retryable = resp.status_code in RETRY_STATUS or resp.status_code >= 500
            if not retryable:
                raise AnthropicHttpError(f"Anthropic-API antwortete mit {resp.status_code}")
            detail = f"Status {resp.status_code}"
        if attempt < MAX_ATTEMPTS - 1:
            delay = retry_delay(attempt, resp)
            log.warning(
                "Anthropic-Aufruf fehlgeschlagen (%s), neuer Versuch in %.1f s", detail, delay
            )
            await asyncio.sleep(delay)
    raise AnthropicHttpError(
        f"Anthropic-API nach {MAX_ATTEMPTS} Versuchen nicht erreichbar ({detail})"
    )
