"""Agenten-Tokens: Erzeugen, Prüfen und Berühren (Change agenten-mcp-zugang, D4).

Der Klartext (`lec_mcp_` + 32 Zufallsbytes, base64url) verlässt dieses Modul nur als
Rückgabewert von `create_token`; gespeichert wird allein der SHA-256-Hash. Der Wert taucht in
keiner Log- oder Fehlermeldung auf.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import unicodedata
from datetime import UTC, datetime, timedelta

from app.models import AgentToken
from app.repository import Repository

log = logging.getLogger("lector.mcp.tokens")

TOKEN_PREFIX = "lec_mcp_"
_DISPLAY_PREFIX_LEN = 8
# Zulässige Gültigkeiten in Tagen; None = unbegrenzt.
VALID_DAYS: tuple[int | None, ...] = (30, 90, 365, None)
NAME_MAX_LEN = 64


def validate_name(name: str) -> str:
    """Name getrimmt zurückgeben; wirft `ValueError` bei leer, zu lang oder Steuerzeichen.

    Steuerzeichen schließen auch Zeilenumbrüche ein: der Name ist genau eine Zeile."""
    name = name.strip()
    if not name:
        raise ValueError("Der Name darf nicht leer sein.")
    if len(name) > NAME_MAX_LEN:
        raise ValueError(f"Der Name darf höchstens {NAME_MAX_LEN} Zeichen lang sein.")
    if any(unicodedata.category(ch).startswith("C") for ch in name):
        raise ValueError("Der Name darf keine Steuerzeichen oder Zeilenumbrüche enthalten.")
    return name


def hash_token(value: str) -> str:
    """SHA-256 (hex) des ganzen Token-Werts."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_token() -> tuple[str, str, str]:
    """Liefert `(klartext, hash, anzeige_praefix)`; Präfix = erste 8 Zeichen nach `lec_mcp_`."""
    secret = secrets.token_urlsafe(32)
    value = TOKEN_PREFIX + secret
    return value, hash_token(value), secret[:_DISPLAY_PREFIX_LEN]


def create_token(
    repo: Repository,
    *,
    name: str,
    tier: int,
    created_by: str | None,
    valid_days: int | None,
    now: datetime | None = None,
) -> tuple[AgentToken, str]:
    """Legt ein Token an und liefert `(datensatz, klartext)`. Den Klartext gibt es nur hier.

    Wirft `ValueError` bei ungültigem Namen (leer, über 64 Zeichen, Steuerzeichen), Stufe
    außerhalb 0–2 oder nicht erlaubter Gültigkeit und `AgentTokenNameTakenError`, wenn der
    Name unter aktiven Tokens schon vergeben ist."""
    name = validate_name(name)
    if tier not in (0, 1, 2):
        raise ValueError("Die Stufe muss 0, 1 oder 2 sein.")
    if valid_days not in VALID_DAYS:
        raise ValueError("Die Gültigkeit muss 30, 90, 365 Tage oder unbegrenzt sein.")
    current = now or datetime.now(UTC)
    expires = None if valid_days is None else current + timedelta(days=valid_days)
    value, token_hash, prefix = generate_token()
    record = repo.create_agent_token(
        name=name,
        tier=tier,
        token_hash=token_hash,
        token_prefix=prefix,
        created_by=created_by,
        expires_at=expires,
        now=current,
    )
    return record, value


def extract_token(header_value: str | None) -> str | None:
    """Zieht den Token-Wert aus einem `Authorization`-Headerwert (mit oder ohne `Bearer `)."""
    if not header_value:
        return None
    value = header_value.strip()
    if value[:7].lower() == "bearer ":
        value = value[7:].strip()
    if not value.startswith(TOKEN_PREFIX):
        return None
    return value


def verify_header(
    repo: Repository, header_value: str | None, now: datetime | None = None
) -> AgentToken | None:
    """Prüft einen `Authorization`-Headerwert. Nur ein bekanntes, nicht widerrufenes und nicht
    abgelaufenes Token ergibt einen Datensatz, alles andere `None`. Ein Fehler beim
    Datenbankzugriff ergibt ebenfalls `None` (fail-closed); geloggt wird nur der Fehlertyp."""
    value = extract_token(header_value)
    if value is None:
        return None
    try:
        record = repo.get_agent_token_by_hash(hash_token(value))
    except Exception as exc:
        log.warning("Agenten-Token-Prüfung fehlgeschlagen (%s)", type(exc).__name__)
        return None
    if record is None or record.status(now) != "aktiv":
        return None
    return record


def touch(repo: Repository, token: AgentToken, now: datetime | None = None) -> None:
    """Vermerkt die Nutzung (`last_used_at`, höchstens je Minute); Fehler stören nicht."""
    try:
        repo.touch_agent_token(token.id, now)
    except Exception as exc:
        log.warning("last_used_at nicht aktualisiert (%s)", type(exc).__name__)
