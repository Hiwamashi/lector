"""Lesende MCP-Werkzeuge der Stufe 0 (Change agenten-mcp-zugang, D5, Aufgabe 3.2).

Übersicht, Rechnungsliste und -detail, Vorgänge und Archivsuche. Die Werkzeuge nutzen dieselben
Abfragen und Ausgabe-Modelle wie die App-Schnittstelle (`overview_context`,
`build_invoice_detail`, `DocumentOut`, `list_archive`) und ändern nichts. Sie liefern nur
Metadaten und Zahldaten, nie den Text oder Inhalt eines Dokuments (kein OCR-Text, kein
Fundsatz der Zahlarterkennung). Titel, Korrespondent und Verwendungszweck sind Fremdtext.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.api import MAX_ID, DocumentOut, make_path_masker
from app.api_invoices import build_invoice_detail, build_invoice_out
from app.invoice_overview import FILTERED_LIMIT, overview_context
from app.mcp.registry import ToolContext, ToolDef, ToolError, ToolOutput, register
from app.models import DocStatus, SevdeskStatus
from app.paperless_sync import ARCHIVE_SORTS

MAX_LIMIT = 200
DEFAULT_LIMIT = 50
# Obergrenze der Zählung in `get_overview` (wie die gefilterte Übersicht).
OVERVIEW_MAX = FILTERED_LIMIT

ExportStatus = Literal[tuple(s.value for s in SevdeskStatus)]  # type: ignore[valid-type]
ProcessingStatus = Literal[tuple(s.value for s in DocStatus)]  # type: ignore[valid-type]
ArchiveSort = Literal[ARCHIVE_SORTS]  # type: ignore[valid-type]


def _link(ctx: ToolContext, path: str) -> str:
    """Absolute Adresse mit `LECTOR_PUBLIC_URL`, ohne sie der relative Pfad."""
    base = (getattr(ctx.settings, "lector_public_url", "") or "").strip().rstrip("/")
    return f"{base}{path}"


def _day(value) -> str | None:
    return value.date().isoformat() if value is not None else None


# ---- Eingabemodelle ---------------------------------------------------------------------


class OverviewIn(BaseModel):
    pass


class ListInvoicesIn(BaseModel):
    q: str | None = Field(None, max_length=200, description="Suchtext in Titel und Korrespondent.")
    date_from: date | None = Field(None, description="Belegdatum ab (JJJJ-MM-TT).")
    date_to: date | None = Field(None, description="Belegdatum bis einschließlich (JJJJ-MM-TT).")
    it_consulting: bool = Field(False, description="Nur Rechnungen im Kontext IT-Consulting.")
    export_status: ExportStatus | None = Field(None, description="Export-Stand nach sevDesk.")
    to_pay: bool = Field(
        False,
        description="Nur zu überweisende Rechnungen, früheste Fälligkeit zuerst.",
    )
    limit: int = Field(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0, le=MAX_ID)


class InvoiceIdIn(BaseModel):
    invoice_id: int = Field(ge=1, le=MAX_ID, description="Rechnungs-ID aus list_invoices.")


class ListProcessingIn(BaseModel):
    status: ProcessingStatus | None = None
    q: str | None = Field(None, max_length=200, description="Suchtext im Dateinamen.")
    period: Literal["24h", "7d", "30d"] | None = None
    limit: int = Field(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0, le=MAX_ID)


class SearchArchiveIn(BaseModel):
    q: str | None = Field(None, max_length=200, description="Suchtext (Paperless-Suche).")
    date_from: date | None = Field(None, description="Dokumentdatum ab (JJJJ-MM-TT).")
    date_to: date | None = Field(None, description="Dokumentdatum bis (JJJJ-MM-TT).")
    sort: ArchiveSort = ARCHIVE_SORTS[0]
    page: int = Field(1, ge=1, le=10000)


# ---- Handler ----------------------------------------------------------------------------


async def get_overview(ctx: ToolContext, args: OverviewIn) -> ToolOutput:
    invoices = ctx.repo.list_invoices(limit=OVERVIEW_MAX)
    unpaid = [i for i in invoices if not i.paid]
    to_pay = [i for i in unpaid if i.payment_method in ("ueberweisung", "unbekannt")]
    by_status = Counter(str(i.sevdesk_status) for i in invoices)
    state = ctx.repo.get_sevdesk_sync_state()
    last_sync = state.last_success_at.isoformat() if state.last_success_at else None
    structured = {
        "open_invoices": len(unpaid),
        "to_pay": len(to_pay),
        "export_status": {s.value: by_status.get(s.value, 0) for s in SevdeskStatus},
        "last_sync": last_sync,
        "last_sync_error": state.last_error,
        "total": len(invoices),
        "truncated": len(invoices) >= OVERVIEW_MAX,
    }
    text = (
        f"{len(unpaid)} Rechnungen nicht überwiesen, davon {len(to_pay)} zu überweisen. "
        f"Letzter Belegabruf: {last_sync or 'noch nie'}."
    )
    return ToolOutput(text=text, structured=structured)


async def list_invoices(ctx: ToolContext, args: ListInvoicesIn) -> ToolOutput:
    # Kontext- und Zeitraumfilter laufen in Python über die geladene Menge; dann wird groß
    # geladen und erst danach geblättert.
    wide = args.it_consulting or args.date_from is not None or args.date_to is not None
    view = overview_context(
        ctx.repo,
        ctx.settings,
        ctx.sync,
        sevdesk=args.export_status,
        q=args.q,
        ctx="it" if args.it_consulting else None,
        open_=None,
        dup=None,
        review=None,
        sort=None,
        dir=None,
        zahlart="offen" if args.to_pay else None,
        limit=FILTERED_LIMIT if wide else args.limit,
        offset=0 if wide else args.offset,
    )
    rows = view["rows"]
    truncated = view["truncated"]
    if wide:
        if args.date_from or args.date_to:
            rows = [
                r
                for r in rows
                if r.inv.document_date is not None
                and (args.date_from is None or r.inv.document_date.date() >= args.date_from)
                and (args.date_to is None or r.inv.document_date.date() <= args.date_to)
            ]
        end = args.offset + args.limit
        truncated = truncated or len(rows) > end
        rows = rows[args.offset : end]
    with_sevdesk = bool(ctx.sync.sevdesk_enabled)
    items = []
    for r in rows:
        item = build_invoice_out(r, with_sevdesk=with_sevdesk).model_dump(mode="json")
        item["document_date"] = _day(r.inv.document_date)
        item["recipient"] = r.inv.recipient_label
        item["link"] = _link(ctx, f"/invoices/{r.inv.id}")
        items.append(item)
    text = f"{len(items)} Rechnungen" + (" (weitere vorhanden)." if truncated else ".")
    return ToolOutput(
        text=text,
        structured={
            "invoices": items,
            "limit": args.limit,
            "offset": args.offset,
            "truncated": truncated,
        },
    )


async def get_invoice(ctx: ToolContext, args: InvoiceIdIn) -> ToolOutput:
    target = str(args.invoice_id)
    inv = ctx.repo.get_invoice(args.invoice_id)
    if inv is None:
        raise ToolError("Rechnung nicht gefunden.", target=target)
    detail = build_invoice_detail(
        ctx.repo, ctx.settings, ctx.sync, inv, with_sevdesk=bool(ctx.sync.sevdesk_enabled)
    )
    # Kein Fundsatz aus dem Dokumenttext (payment_hint) und kein EPC-Text; nur Zahldaten.
    data = detail.model_dump(mode="json", exclude={"payment_hint", "epc_payload"})
    data["document_date"] = _day(inv.document_date)
    data["recipient"] = inv.recipient_label
    data["link"] = _link(ctx, f"/invoices/{inv.id}")
    data["events"] = [
        {
            "timestamp": e["timestamp"].isoformat() if e["timestamp"] else None,
            "event_type": e["event_type"],
            "message": e["message"],
        }
        for e in ctx.repo.list_invoice_events(inv.id)
    ]
    return ToolOutput(
        text=f"Rechnung {inv.id}: {inv.title or 'ohne Titel'}.", structured=data, target=target
    )


async def list_processing(ctx: ToolContext, args: ListProcessingIn) -> ToolOutput:
    from app import main  # spät, wie in der App-Schnittstelle (main importiert die Schnittstelle)

    mask = make_path_masker(ctx.settings)
    status, search, since = main._filters(args.status, args.q, args.period)
    documents = ctx.repo.list_documents(
        status=status, search=search, since=since, limit=args.limit, offset=args.offset
    )
    stored = ctx.repo.status_counts()
    items = []
    for doc in documents:
        item = DocumentOut.from_document(doc, mask).model_dump(mode="json")
        item["link"] = _link(ctx, f"/documents/{doc.id}")
        items.append(item)
    return ToolOutput(
        text=f"{len(items)} Vorgänge.",
        structured={
            "documents": items,
            "counts": {s.value: stored.get(s.value, 0) for s in DocStatus},
            "limit": args.limit,
            "offset": args.offset,
        },
    )


async def search_archive(ctx: ToolContext, args: SearchArchiveIn) -> ToolOutput:
    try:
        result = await ctx.sync.list_archive(
            page=args.page,
            query=(args.q or "").strip() or None,
            created_from=args.date_from.isoformat() if args.date_from else None,
            created_to=args.date_to.isoformat() if args.date_to else None,
            sort=args.sort,
        )
    except httpx.HTTPError:
        raise ToolError("Paperless ist gerade nicht erreichbar.") from None
    rows = [
        {
            "paperless_id": r.paperless_id,
            "title": r.title,
            "correspondent": r.correspondent,
            "document_type": r.document_type,
            "tags": list(r.tags),
            "document_date": _day(r.document_date),
            "lector_document_id": r.lector_document_id,
            "link": _link(ctx, f"/paperless/{r.paperless_id}"),
        }
        for r in result.rows
    ]
    return ToolOutput(
        text=f"{result.count} Treffer, Seite {result.page} von {result.total_pages}.",
        structured={
            "rows": rows,
            "count": result.count,
            "page": result.page,
            "total_pages": result.total_pages,
        },
    )


# ---- Registrierung ----------------------------------------------------------------------

register(
    ToolDef(
        name="get_overview",
        tier=0,
        kind="read",
        feature="paperless_sync",
        title="Übersicht",
        description=(
            "Liest Kennzahlen: nicht überwiesene und zu überweisende Rechnungen, Export-Stand "
            "nach sevDesk und letzter Belegabruf. Ändert nichts."
        ),
        input_model=OverviewIn,
        handler=get_overview,
    )
)
register(
    ToolDef(
        name="list_invoices",
        tier=0,
        kind="read",
        feature="paperless_sync",
        title="Rechnungen auflisten",
        description=(
            "Listet Rechnungen mit Titel, Korrespondent, Datum, Betrag, Empfänger, Zahlart, "
            "Fälligkeit, überwiesen, Export-Stand und Link; filterbar nach Suchtext, Zeitraum, "
            "Kontext IT-Consulting, Export-Stand und zu überweisen (früheste Fälligkeit zuerst). "
            "Liefert keinen Dokumenttext, ändert nichts."
        ),
        input_model=ListInvoicesIn,
        handler=list_invoices,
        foreign_text=True,
    )
)
register(
    ToolDef(
        name="get_invoice",
        tier=0,
        kind="read",
        feature="paperless_sync",
        title="Rechnung anzeigen",
        description=(
            "Liest eine Rechnung mit Zahldaten, Verlauf und Treffern im Belegabgleich. "
            "Liefert keinen Dokumenttext, ändert nichts."
        ),
        input_model=InvoiceIdIn,
        handler=get_invoice,
        foreign_text=True,
    )
)
register(
    ToolDef(
        name="list_processing",
        tier=0,
        kind="read",
        title="Verarbeitungsvorgänge",
        description=(
            "Listet Verarbeitungsvorgänge (neueste zuerst) mit Status und Fehler sowie die "
            "Zähler je Status. Ändert nichts."
        ),
        input_model=ListProcessingIn,
        handler=list_processing,
        foreign_text=True,
    )
)
register(
    ToolDef(
        name="search_archive",
        tier=0,
        kind="read",
        feature="archive",
        title="Archiv durchsuchen",
        description=(
            "Durchsucht das Paperless-Archiv und liefert Metadaten (Titel, Korrespondent, Typ, "
            "Tags, Datum, Link), keinen Dokumentinhalt. Ändert nichts."
        ),
        input_model=SearchArchiveIn,
        handler=search_archive,
        foreign_text=True,
    )
)
