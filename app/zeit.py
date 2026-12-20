"""Ortszeit der Oberfläche, unabhängig vom Basis-Image des Containers.

Die Umrechnung ohne Zonenangabe (`astimezone` ohne Argument) folgt der Systemzone des
Prozesses. Bringt das Image keine Zonendaten mit, greift `TZ` nicht, und Uhrzeiten erscheinen in
UTC. Alle Anzeigen gehen deshalb über diese Zone. Sie kommt aus der Prozess-Umgebung `TZ`
(Standard Europe/Berlin; im Container setzt die Compose-Datei `TZ`, ein Eintrag nur in `.env`
greift hier nicht); die Zonendaten liefert das Paket `tzdata`.

Herkunft: JAC-Fork von Lector (Change `fork-rueckfluss`), ohne die dortige Tagesgrenzen-Hilfe.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

STANDARD_ZONE = "Europe/Berlin"


@lru_cache(maxsize=1)
def zone() -> ZoneInfo:
    """Zone aus `TZ`; ein unbekannter oder leerer Wert fällt auf Europe/Berlin zurück."""
    name = (os.environ.get("TZ") or "").strip() or STANDARD_ZONE
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(STANDARD_ZONE)


def ortszeit(value: datetime) -> datetime:
    """Zeitpunkt in Ortszeit. Naive Werte gelten als UTC (so speichert die Datenbank)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(zone())
