"""Seite „Agenten-Zugänge“ unter /agenten (Change agenten-mcp-zugang, D8).

Zugänge anlegen und widerrufen und die letzten Aufrufe der Agenten ansehen. Nur eine
Browser-Sitzung darf die Seite öffnen: Anfragen mit Zugangsschlüssel der App (Bearer) bekommen
403. Die Herkunftsprüfung der Formular-POSTs übernimmt die Zugangsschicht (`app/auth.py`).
Ohne `FEATURE_AGENT_MCP` antwortet jede Route mit 404.

Der Klartext eines Tokens steht allein in der Antwort auf das Anlegen (`Cache-Control:
no-store`). Er wird weder gespeichert noch protokolliert; die Log-Zeilen tragen nur Name, Stufe
und Betreiber.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from .auth import bearer_token
from .mcp.tokens import NAME_MAX_LEN, VALID_DAYS, create_token, validate_name
from .repository import AgentTokenNameTakenError

log = logging.getLogger("lector.web.agenten")

router = APIRouter()

TIER_LABELS = {0: "Lesen", 1: "Pflegen", 2: "Exportieren"}
TIER_HELP = {
    0: "Lesen: Rechnungen, Verarbeitung und Archiv-Metadaten ansehen, nichts verändern.",
    1: (
        "Pflegen: zusätzlich Rechnungen als überwiesen markieren, Zahlart und Fälligkeit "
        "korrigieren, Empfänger setzen, zum sevDesk-Export vormerken."
    ),
    2: (
        "Exportieren: zusätzlich einzelne Rechnungen nach sevDesk exportieren "
        "(nur ohne Sperre und Rückfragegrund)."
    ),
}
# Formularwert → Tage; `None` = unbegrenzt.
VALIDITY_CHOICES: tuple[tuple[str, int | None, str], ...] = tuple(
    ("unbegrenzt" if d is None else str(d), d, "unbegrenzt" if d is None else f"{d} Tage")
    for d in VALID_DAYS
)
DEFAULT_VALIDITY = "90"
CALL_LIMIT = 50


def _guard(request: Request) -> None:
    """404 ohne Schalter, 403 für Anfragen mit Zugangsschlüssel (nur Browser-Sitzung)."""
    settings = getattr(request.app.state, "settings", None)
    if settings is None or not settings.feature_agent_mcp:
        raise HTTPException(status_code=404)
    if bearer_token(request) is not None:
        raise HTTPException(status_code=403, detail="Nur in einer Browser-Sitzung.")


def _operator(request: Request) -> str | None:
    """Betreibername aus der Sitzung (OIDC); ohne Anmeldung `None`."""
    session = request.scope.get("session") or {}
    return session.get("user") or None


def _dt(value: str | None) -> datetime | None:
    """Zeitstempel der Datenbank (`YYYY-MM-DD HH:MM:SS`, UTC) als datetime."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    except ValueError:
        return None


def _page_context(request: Request, **extra: Any) -> dict[str, Any]:
    repo = request.app.state.repo
    now = datetime.now(UTC)
    rows = [
        {
            "id": t.id,
            "name": t.name,
            "tier": t.tier,
            "tier_label": TIER_LABELS.get(t.tier, str(t.tier)),
            "prefix": t.token_prefix,
            "expires_at": _dt(t.expires_at),
            "last_used_at": _dt(t.last_used_at),
            "status": t.status(now),
        }
        for t in repo.list_agent_tokens()
    ]
    names = {t["id"]: t["name"] for t in rows}
    calls = [
        {
            "created_at": _dt(c.created_at),
            "token_name": names.get(c.token_id, "—"),
            "tool": c.tool,
            "target": c.target,
            "outcome": c.outcome,
            "message": c.message,
        }
        for c in repo.list_agent_calls(CALL_LIMIT)
    ]
    ctx: dict[str, Any] = {
        "tokens": rows,
        "calls": calls,
        "tier_labels": TIER_LABELS,
        "tier_help": TIER_HELP,
        "validity_choices": VALIDITY_CHOICES,
        "name_max_len": NAME_MAX_LEN,
        "form": {"name": "", "stufe": "0", "gueltigkeit": DEFAULT_VALIDITY},
        "error": None,
        "rueckfrage": None,
    }
    ctx.update(extra)
    return ctx


def _render(request: Request, name: str, ctx: dict[str, Any], status: int = 200) -> Response:
    from . import main  # spät: main bindet diesen Router ein (Zirkelbezug beim Import)

    response = main.templates.TemplateResponse(request, name, ctx, status_code=status)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/agenten")
async def agents_page(request: Request) -> Response:
    _guard(request)
    return _render(request, "agenten.html", _page_context(request))


@router.post("/agenten/anlegen")
async def agents_create(
    request: Request,
    name: str = Form(""),
    stufe: str = Form("0"),
    gueltigkeit: str = Form(DEFAULT_VALIDITY),
    bestaetigt: str = Form(""),
) -> Response:
    _guard(request)
    form = {"name": name.strip(), "stufe": stufe, "gueltigkeit": gueltigkeit}
    days = {key: d for key, d, _ in VALIDITY_CHOICES}
    error = None
    try:
        form["name"] = validate_name(name)
    except ValueError as exc:
        error = str(exc)
    if error is None and (stufe not in ("0", "1", "2") or gueltigkeit not in days):
        error = "Bitte Stufe und Gültigkeit aus der Auswahl wählen."
    if error:
        return _render(request, "agenten.html", _page_context(request, form=form, error=error), 422)
    if bestaetigt != "1":
        # Ohne JavaScript antwortet der Server mit der Rückfrage (Muster wie beim Zusammenführen).
        return _render(
            request,
            "agenten.html",
            _page_context(request, form=form, rueckfrage="anlegen"),
        )
    operator = _operator(request)
    try:
        record, plaintext = create_token(
            request.app.state.repo,
            name=form["name"],
            tier=int(stufe),
            created_by=operator,
            valid_days=days[gueltigkeit],
        )
    except AgentTokenNameTakenError:
        error = "Der Name ist bei einem aktiven Zugang schon vergeben. Bitte wähle einen anderen."
        return _render(request, "agenten.html", _page_context(request, form=form, error=error), 409)
    except ValueError as exc:
        return _render(
            request, "agenten.html", _page_context(request, form=form, error=str(exc)), 422
        )
    log.info(
        "Agenten-Zugang angelegt: name=%r stufe=%d gueltig=%s von=%s",
        record.name,
        record.tier,
        gueltigkeit,
        operator,
    )
    ctx = {
        "token_record": {
            "name": record.name,
            "tier_label": TIER_LABELS.get(record.tier, str(record.tier)),
            "prefix": record.token_prefix,
            "expires_at": _dt(record.expires_at),
        },
        "plaintext": plaintext,
    }
    return _render(request, "agenten_neu.html", ctx)


@router.post("/agenten/{token_id:int}/widerrufen")
async def agents_revoke(
    request: Request, token_id: int, bestaetigt: str = Form("")
) -> Response:
    _guard(request)
    repo = request.app.state.repo
    record = repo.get_agent_token(token_id)
    if record is None:
        raise HTTPException(status_code=404)
    if bestaetigt != "1":
        return _render(
            request,
            "agenten.html",
            _page_context(request, rueckfrage="widerrufen", rueckfrage_token=record),
        )
    operator = _operator(request)
    if repo.revoke_agent_token(token_id, revoked_by=operator):
        log.info("Agenten-Zugang widerrufen: name=%r von=%s", record.name, operator)
    return RedirectResponse("/agenten", status_code=303)
