"""App-Schnittstelle: Rechnungs-Endpunkte (Change app-schnittstelle-alltag, design.md D1, D6, D10).

Rechnungsliste und -detail mit GiroCode-Zahldaten, Zahldaten korrigieren, „überwiesen“ setzen
sowie SevDesk-Angaben, Export, Belegabgleich und Belegabzug unter `/api/v1`. Nutzt `ApiError`,
die Bereichs-Abhängigkeiten (`require_invoices`, `require_sevdesk`) aus `api.py` und
`invoice_overview.overview_context`. Eingehängt in `main` wie `api.router`.
"""

from __future__ import annotations

import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from . import invoice_overview
from .api import (
    MAX_ID,
    MAX_LIMIT,
    ApiError,
    UtcTime,
    feature_flags,
    require_invoices,
    require_sevdesk,
)
from .girocode import PaymentData, epc_payload, valid_iban
from .invoice_overview import (
    InvoiceRow,
    SevdeskCandidate,
    build_rows,
    candidates_of,
    overview_context,
)
from .models import PaperlessInvoice
from .paperless_sync import MatchDecision, PaperlessSync
from .repository import Repository

router = APIRouter()


# ---- Ausgabemodelle ---------------------------------------------------------------------


class ContextOut(BaseModel):
    """Einstufung der Rechnung (z. B. IT-Consulting) mit Begründung."""

    bucket: Literal["it", "unsure", "not_it", "unknown"]
    confidence: float | None
    source: str
    detail: str | None


class MatchOut(BaseModel):
    """Abgleichstand mit den SevDesk-Belegen."""

    state: str
    voucher_id: str | None
    score: float | None


class BlockersOut(BaseModel):
    """Harte Export-Sperre (`hard`) und Rückfragegründe (`reasons`)."""

    hard: str | None
    reasons: list[str]


class SevdeskOut(BaseModel):
    context: ContextOut
    match: MatchOut
    blockers: BlockersOut


class CandidateOut(BaseModel):
    """Offener ähnlicher Beleg; Beleg-Angaben sind `null`, wenn er nicht (mehr) im Abzug steht."""

    voucher_id: str
    date: str | None
    supplier: str | None
    amount: float | None
    currency: str | None
    score: float | None
    url: str


class InvoiceOut(BaseModel):
    id: int
    paperless_id: int
    title: str | None
    correspondent: str | None
    amount: float | None
    currency: str
    document_date: UtcTime | None
    giro_status: str
    sevdesk_status: str
    paid: bool
    # Zahlart (`ueberweisung`, `lastschrift`, `karte_paypal`, `bezahlt`, `unbekannt`) und
    # Fälligkeit (ISO-Datum); `null`, solange nichts erkannt ist. Herkunft: `einvoice`, `text`,
    # `manual` oder `paperless`.
    payment_method: str | None
    due_date: str | None
    payment_source: str | None
    # Nur bei aktivem SevDesk, sonst `null`.
    sevdesk: SevdeskOut | None


class InvoiceListOut(BaseModel):
    invoices: list[InvoiceOut]
    # Obergrenze der Liste; `truncated` ist wahr, wenn sie gegriffen hat (es gibt dann mehr).
    limit: int
    offset: int
    truncated: bool


class InvoiceDetailOut(InvoiceOut):
    creditor_name: str | None
    iban: str | None
    bic: str | None
    purpose: str | None
    # Fremdtext, aus dem die Zahlart erkannt wurde (nur anzeigen, nie ausführen).
    payment_hint: str | None
    # EPC-Text des GiroCodes; nur bei gültiger IBAN, Empfängername und Betrag, sonst `null`.
    epc_payload: str | None
    sevdesk_voucher_id: str | None
    review_reason: str | None
    error_message: str | None
    candidates: list[CandidateOut] | None


class ExportOutcomeOut(BaseModel):
    status: str
    message: str
    reasons: list[str]
    voucher_id: str | None


class ExportResultOut(BaseModel):
    outcome: ExportOutcomeOut
    invoice: InvoiceDetailOut


class SevdeskStatusOut(BaseModel):
    last_success_at: UtcTime | None
    last_error: str | None
    last_error_at: UtcTime | None


class SevdeskRefreshOut(SevdeskStatusOut):
    ok: bool


# ---- Eingabemodelle ---------------------------------------------------------------------


class PaymentIn(BaseModel):
    """Korrigierte Zahldaten; fehlende oder leere Felder werden gelöscht (wie das Web-Formular)."""

    creditor_name: str | None = None
    iban: str | None = None
    bic: str | None = None
    amount: float | None = Field(default=None, allow_inf_nan=False)
    purpose: str | None = None


class PaidIn(BaseModel):
    paid: bool


class PaymentMethodIn(BaseModel):
    """Zahlart von Hand setzen; `due_date` leer oder `null` löscht die Fälligkeit."""

    payment_method: Literal["ueberweisung", "lastschrift", "karte_paypal", "bezahlt", "unbekannt"]
    due_date: datetime.date | None = None


class ExportIn(BaseModel):
    confirm: bool = False


class MatchDecisionIn(BaseModel):
    decision: Literal["confirm", "reject"]


# ---- Hilfen -----------------------------------------------------------------------------


def _repo(request: Request) -> Repository:
    return request.app.state.repo


def _sync(request: Request) -> PaperlessSync:
    return request.app.state.sync


def _invoice_not_found() -> ApiError:
    return ApiError(404, "not_found", "Rechnung nicht gefunden.")


def _load_invoice(request: Request, invoice_id: int) -> PaperlessInvoice:
    """Die Rechnung oder 404; eine Kennung außerhalb von 1..2**63-1 gibt es nie."""
    inv = None
    if 1 <= invoice_id <= MAX_ID:
        inv = _repo(request).get_invoice(invoice_id)
    if inv is None:
        raise _invoice_not_found()
    return inv


def _sevdesk_out(row: InvoiceRow) -> SevdeskOut:
    a = row.assessment
    return SevdeskOut(
        context=ContextOut(
            bucket=row.bucket, confidence=a.confidence, source=str(a.source), detail=a.detail
        ),
        match=MatchOut(
            state=str(row.match.state), voucher_id=row.match.voucher_id, score=row.match.score
        ),
        blockers=BlockersOut(hard=row.blockers.hard, reasons=list(row.blockers.reasons)),
    )


def _base_fields(row: InvoiceRow, with_sevdesk: bool) -> dict:
    inv = row.inv
    return {
        "id": inv.id,
        "paperless_id": inv.paperless_id,
        "title": inv.title,
        "correspondent": inv.correspondent,
        "amount": inv.amount,
        "currency": inv.currency,
        "document_date": inv.document_date,
        "giro_status": str(inv.giro_status),
        "sevdesk_status": str(inv.sevdesk_status),
        "paid": inv.paid,
        "payment_method": inv.payment_method,
        "due_date": inv.due_date.isoformat() if inv.due_date else None,
        "payment_source": inv.payment_source,
        "sevdesk": _sevdesk_out(row) if with_sevdesk else None,
    }


def build_invoice_out(row: InvoiceRow, *, with_sevdesk: bool) -> InvoiceOut:
    """Listenzeile ohne `Request` (auch für die MCP-Werkzeuge)."""
    return InvoiceOut(**_base_fields(row, with_sevdesk))


def _epc(inv: PaperlessInvoice) -> str | None:
    """EPC-Text nur bei gültiger IBAN, Empfängername, Betrag 0,01 bis 999 999 999,99 und
    Währung EUR (Grenzen des EPC-Payloads); sonst `None`."""
    if (
        not valid_iban(inv.iban)
        or not inv.creditor_name
        or inv.amount is None
        or not 0.01 <= inv.amount <= 999999999.99
        or inv.currency != "EUR"
    ):
        return None
    try:
        return epc_payload(
            PaymentData(
                creditor_name=inv.creditor_name,
                iban=inv.iban,
                bic=inv.bic,
                amount=inv.amount,
                currency=inv.currency,
                purpose=inv.purpose,
            )
        )
    except ValueError:
        return None


def _candidate_out(c: SevdeskCandidate) -> CandidateOut:
    v = c.voucher
    return CandidateOut(
        voucher_id=c.match.voucher_id,
        date=v.voucher_date if v else None,
        supplier=v.supplier_name if v else None,
        amount=v.sum_gross if v else None,
        currency=v.currency if v else None,
        score=c.match.score,
        url=c.url,
    )


def _detail(request: Request, inv: PaperlessInvoice) -> InvoiceDetailOut:
    """Rechnungsdetail; Einstufung, Abgleich, Sperren und Kandidaten wie die Detailansicht
    des Webs (`build_rows`/`candidates_of`), nur bei aktivem SevDesk."""
    return build_invoice_detail(
        _repo(request),
        request.app.state.settings,
        _sync(request),
        inv,
        with_sevdesk=feature_flags(request)["sevdesk"],
    )


def build_invoice_detail(
    repo: Repository,
    settings,
    sync: PaperlessSync,
    inv: PaperlessInvoice,
    *,
    with_sevdesk: bool,
) -> InvoiceDetailOut:
    """Detail ohne `Request` (auch für die MCP-Werkzeuge): dieselbe Berechnung wie die Route."""
    option = sync.recipient_option_available(settings.sevdesk_context_label)
    row = build_rows(
        repo,
        [inv],
        context_label=settings.sevdesk_context_label,
        threshold=settings.sevdesk_context_min_confidence,
        option_available=option,
    ).rows[0]
    return InvoiceDetailOut(
        **_base_fields(row, with_sevdesk),
        creditor_name=inv.creditor_name,
        iban=inv.iban,
        bic=inv.bic,
        purpose=inv.purpose,
        payment_hint=inv.payment_hint,
        epc_payload=_epc(inv),
        sevdesk_voucher_id=inv.sevdesk_voucher_id,
        review_reason=inv.review_reason,
        error_message=inv.error_message,
        candidates=(
            [_candidate_out(c) for c in candidates_of(repo, row)] if with_sevdesk else None
        ),
    )


def _fresh_detail(request: Request, invoice_id: int) -> InvoiceDetailOut:
    """Detail nach einer Änderung neu aus der Datenbank lesen."""
    return _detail(request, _load_invoice(request, invoice_id))


# ---- Liste und Detail (D6) --------------------------------------------------------------


@router.get(
    "/api/v1/invoices", response_model=InvoiceListOut, dependencies=[Depends(require_invoices)]
)
async def list_invoices(
    request: Request,
    q: str | None = Query(None, max_length=200),
    open: bool = False,
    zahlart: str | None = Query(None, max_length=20),
    sort: str | None = None,
    dir: str | None = None,
    limit: Annotated[int | None, Query()] = None,
    offset: Annotated[int, Query()] = 0,
) -> InvoiceListOut:
    """Rechnungsliste mit Suchtext, Sortierung (`date`, `title`, `correspondent`, `amount`,
    `giro`, `sevdesk`, `paid`, `due_date`; `dir` = `asc`|`desc`) und dem Filter `open` (nicht
    überwiesen, als SQL-Bedingung vor der Obergrenze). `zahlart=offen` („Zu überweisen“:
    Überweisung oder unbekannt, nicht überwiesen) sortiert ohne eigenes `sort` nach
    Fälligkeit aufsteigend, leere Fälligkeit zuletzt. Treffer, Reihenfolge und Obergrenze
    (`limit`, `truncated`) kommen aus `overview_context` wie in der
    Web-Übersicht. `limit` wird auf 1 bis 200 begrenzt (Standard 200, nicht abgelehnt),
    `offset` auf Werte ab 0; die Antwort nennt die verwendeten Werte, `truncated` ist
    genau dann wahr, wenn weitere Rechnungen folgen."""
    limit = invoice_overview.UNFILTERED_LIMIT if limit is None else limit
    limit = max(1, min(limit, MAX_LIMIT))
    offset = max(0, min(offset, MAX_ID))
    ctx = overview_context(
        _repo(request),
        request.app.state.settings,
        _sync(request),
        sevdesk=None,
        q=q,
        ctx=None,
        open_=None,
        dup=None,
        review=None,
        sort=sort,
        dir=dir,
        zahlart=zahlart,
        paid=False if open else None,
        limit=limit,
        offset=offset,
    )
    with_sevdesk = feature_flags(request)["sevdesk"]
    return InvoiceListOut(
        invoices=[InvoiceOut(**_base_fields(r, with_sevdesk)) for r in ctx["rows"]],
        limit=ctx["limit"],
        offset=ctx["offset"],
        truncated=ctx["truncated"],
    )


@router.get(
    "/api/v1/invoices/{invoice_id}",
    response_model=InvoiceDetailOut,
    dependencies=[Depends(require_invoices)],
)
async def invoice_detail(request: Request, invoice_id: int) -> InvoiceDetailOut:
    return _detail(request, _load_invoice(request, invoice_id))


@router.put(
    "/api/v1/invoices/{invoice_id}/payment",
    response_model=InvoiceDetailOut,
    dependencies=[Depends(require_invoices)],
)
async def save_payment(request: Request, invoice_id: int, body: PaymentIn) -> InvoiceDetailOut:
    """Zahldaten korrigieren (`save_giro_edits`). Eine ungültige IBAN wird wie im Web
    gespeichert; der GiroCode-Stand ist dann `failed` und es gibt keinen EPC-Text."""
    _load_invoice(request, invoice_id)

    def clean(value: str | None) -> str | None:
        return (value or "").strip() or None

    await _sync(request).save_giro_edits(
        invoice_id,
        creditor_name=clean(body.creditor_name),
        iban=clean(body.iban),
        bic=clean(body.bic),
        amount=None if body.amount is None else round(body.amount, 2),
        purpose=clean(body.purpose),
    )
    return _fresh_detail(request, invoice_id)


@router.put(
    "/api/v1/invoices/{invoice_id}/paid",
    response_model=InvoiceDetailOut,
    dependencies=[Depends(require_invoices)],
)
async def set_paid(request: Request, invoice_id: int, body: PaidIn) -> InvoiceDetailOut:
    """„Überwiesen“ setzen oder zurücknehmen (mit Rückschrieb nach Paperless wie im Web)."""
    _load_invoice(request, invoice_id)
    await _sync(request).set_paid(invoice_id, body.paid)
    return _fresh_detail(request, invoice_id)


@router.put(
    "/api/v1/invoices/{invoice_id}/payment-method",
    response_model=InvoiceDetailOut,
    dependencies=[Depends(require_invoices)],
)
async def set_payment_method(
    request: Request, invoice_id: int, body: PaymentMethodIn
) -> InvoiceDetailOut:
    """Zahlart und Fälligkeit korrigieren (Herkunft `manual`, Change zahlart-erkennen). Schreibt
    zuerst nach Paperless: ist es nicht erreichbar, antwortet 502 `paperless_unavailable`; fehlt
    das Feld oder die Option dort, antwortet 409 `payment_field_missing`. Lokal bleibt dann alles
    beim Alten. Eine ungültige Zahlart lehnt schon die Validierung mit 422 ab."""
    _load_invoice(request, invoice_id)
    try:
        found = await _sync(request).set_payment_method(
            invoice_id, body.payment_method, body.due_date
        )
    except ValueError as exc:
        raise ApiError(409, "payment_field_missing", str(exc)) from exc
    if not found:
        raise _invoice_not_found()
    return _fresh_detail(request, invoice_id)


# ---- SevDesk (D10) ----------------------------------------------------------------------


@router.post(
    "/api/v1/invoices/{invoice_id}/export",
    response_model=ExportResultOut,
    dependencies=[Depends(require_sevdesk)],
)
async def export_invoice(request: Request, invoice_id: int, body: ExportIn) -> ExportResultOut:
    """Exportiert eine Rechnung nach SevDesk. Der Ausgang (auch Sperre, Rückfrage, Fehler) ist
    kein Fehler der Schnittstelle: immer 200 mit `outcome`; nur eine unbekannte Rechnung ist
    404. Bei `needs_confirmation` fragt die App nach und sendet erneut mit `confirm: true`."""
    _load_invoice(request, invoice_id)
    outcome = await _sync(request).export_invoice(invoice_id, confirmed=body.confirm)
    return ExportResultOut(
        outcome=ExportOutcomeOut(
            status=str(outcome.status),
            message=outcome.message,
            reasons=list(outcome.reasons),
            voucher_id=outcome.voucher_id,
        ),
        invoice=_fresh_detail(request, invoice_id),
    )


@router.put(
    "/api/v1/invoices/{invoice_id}/matches/{voucher_id}",
    response_model=InvoiceDetailOut,
    dependencies=[Depends(require_sevdesk)],
)
async def decide_match(
    request: Request, invoice_id: int, voucher_id: str, body: MatchDecisionIn
) -> InvoiceDetailOut:
    """Bestätigt (`confirm`) oder verwirft (`reject`) einen offenen ähnlichen Beleg; gleiche
    Folgen wie im Web (`decide_voucher_match`). Eine wiederholte Entscheidung ist erlaubt;
    ein Beleg, der kein offener ähnlicher Treffer ist, ergibt 404 `match_not_open`."""
    inv = _load_invoice(request, invoice_id)
    result = _sync(request).decide_voucher_match(inv, voucher_id, body.decision == "confirm")
    if result == MatchDecision.NOT_OPEN:
        raise ApiError(
            404, "match_not_open", "Für diesen Beleg gibt es keinen offenen Treffer."
        )
    return _fresh_detail(request, invoice_id)


def _sync_state(request: Request) -> dict:
    state = _repo(request).get_sevdesk_sync_state()
    return {
        "last_success_at": state.last_success_at,
        "last_error": state.last_error,
        "last_error_at": state.last_error_at,
    }


@router.get(
    "/api/v1/sevdesk/status",
    response_model=SevdeskStatusOut,
    dependencies=[Depends(require_sevdesk)],
)
async def sevdesk_status(request: Request) -> SevdeskStatusOut:
    """Stand des letzten Belegabzugs (letzter Erfolg, letzter Fehler)."""
    return SevdeskStatusOut(**_sync_state(request))


@router.post(
    "/api/v1/sevdesk/refresh",
    response_model=SevdeskRefreshOut,
    dependencies=[Depends(require_sevdesk)],
)
async def sevdesk_refresh(request: Request) -> SevdeskRefreshOut:
    """Ruft den Belegabzug aus SevDesk neu ab (`sync_vouchers`, wirft nie) und liefert danach
    den Stand; `ok` ist `false`, wenn der Abruf scheiterte (Fehler steht in `last_error`)."""
    ok = await _sync(request).sync_vouchers()
    return SevdeskRefreshOut(ok=ok, **_sync_state(request))
