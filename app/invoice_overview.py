"""Zeilen der Export-Übersicht (`/invoices`): Einstufung, Abgleich und Export-Sperren.

Eine Hilfsfunktion baut die View-Models für Liste **und** Detailseite. Alles stammt aus
SQLite: Historie, Empfänger-Caches, Treffer und Belegabzug werden je Aufruf **einmal** für die
ganze geladene Menge abgefragt (nicht je Zeile). Es gibt keinen Paperless-, SevDesk- oder
KI-Aufruf beim Seitenaufruf (Design 2/3).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from .config import Settings
from .context_classification import ContextBucket, classify, context_bucket
from .models import (
    ContextAssessment,
    InvoiceVoucherMatch,
    MatchKind,
    PaperlessInvoice,
    SevdeskStatus,
    SevdeskSyncState,
    SevdeskVoucher,
)
from .repository import Repository
from .sevdesk_export_checks import ExportBlockers, export_blockers
from .sevdesk_matching import MatchState, MatchStatus, match_status_for

if TYPE_CHECKING:
    from .paperless_sync import PaperlessSync

# Link auf einen Beleg in SevDesk (Bearbeiten-Ansicht).
SEVDESK_VOUCHER_URL = "https://my.sevdesk.de/fi/edit/type/VOU/id/{id}"

# Filter-Obergrenze: Einstufung und Abgleich laufen in Python über die geladene Menge
# (Design 3); bei aktivem Filter wird deshalb mehr geladen als die ungefilterte Liste zeigt.
UNFILTERED_LIMIT = 200
FILTERED_LIMIT = 5000


@dataclass
class OverviewFilters:
    """Wirksame, kombinierbare Filter der Export-Übersicht."""

    ctx_it: bool = False  # Kontext-Bucket „it“ (ab Schwelle)
    open_only: bool = False  # nicht exportiert und kein Treffer in SevDesk
    duplicate: bool = False  # mögliche Dublette
    review: bool = False  # Status „zu prüfen“
    payment_open: bool = False  # „Zu überweisen“ (SQL-Bedingung, Change zahlart-erkennen)

    @property
    def needs_python(self) -> bool:
        """Filter, die nur über die berechneten Zeilen auszuwerten sind."""
        return self.ctx_it or self.open_only or self.duplicate

    @property
    def active(self) -> bool:
        return (
            self.ctx_it or self.open_only or self.duplicate or self.review or self.payment_open
        )


@dataclass
class InvoiceRow:
    """Eine Rechnung mit allem, was die Übersicht und die Detailseite zusätzlich zeigen."""

    inv: PaperlessInvoice
    assessment: ContextAssessment
    bucket: ContextBucket
    match: MatchStatus
    blockers: ExportBlockers
    matches: list[InvoiceVoucherMatch] = field(default_factory=list)

    @property
    def exportable(self) -> bool:
        """Nicht hart gesperrt (Rückfragegründe sperren nicht, sie verlangen Bestätigung)."""
        return self.blockers.hard is None


@dataclass
class SevdeskCandidate:
    """Offener ähnlicher Treffer samt Beleg für die Detailseite."""

    match: InvoiceVoucherMatch
    voucher: SevdeskVoucher | None
    url: str


@dataclass
class Overview:
    rows: list[InvoiceRow]
    sync_state: SevdeskSyncState
    sync_available: bool


def build_rows(
    repo: Repository,
    invoices: list[PaperlessInvoice],
    *,
    context_label: str,
    threshold: float,
    option_available: bool | None,
) -> Overview:
    """Berechnet Einstufung, Abgleich und Sperren für ``invoices`` mit je einer Abfrage.

    ``option_available``: ``None`` = unbekannt → die Option gilt als vorhanden (die
    Einstufung wird angezeigt); nur ein sicheres ``False`` führt zu „nicht einstufbar“.
    """
    history = repo.correspondent_context_history(context_label)
    caches = repo.get_recipient_caches([i.paperless_id for i in invoices])
    by_invoice: dict[int, list[InvoiceVoucherMatch]] = defaultdict(list)
    for m in repo.list_matches([i.id for i in invoices]):
        by_invoice[m.invoice_id].append(m)
    voucher_ids = {v.voucher_id for v in repo.list_vouchers()}
    state = repo.get_sevdesk_sync_state()
    sync_available = state.last_success_at is not None

    rows: list[InvoiceRow] = []
    for inv in invoices:
        matches = by_invoice.get(inv.id, [])
        assessment = classify(
            inv,
            history,
            caches.get(inv.paperless_id),
            context_label=context_label,
            option_available=option_available is not False,
        )
        rows.append(
            InvoiceRow(
                inv=inv,
                assessment=assessment,
                bucket=context_bucket(assessment, threshold),
                match=match_status_for(inv, matches, voucher_ids, sync_available),
                blockers=export_blockers(inv, matches, voucher_ids, context_label=context_label),
                matches=matches,
            )
        )
    return Overview(rows=rows, sync_state=state, sync_available=sync_available)


def apply_filters(rows: list[InvoiceRow], filters: OverviewFilters) -> list[InvoiceRow]:
    """Wendet die Python-seitigen Filter an (kombiniert mit UND)."""
    result = rows
    if filters.ctx_it:
        result = [r for r in result if r.bucket == "it"]
    if filters.open_only:
        result = [
            r
            for r in result
            if r.exportable
            and r.inv.sevdesk_status != SevdeskStatus.EXPORTED
            and r.match.state != MatchState.IN_SEVDESK
        ]
    if filters.duplicate:
        result = [r for r in result if r.match.state == MatchState.POSSIBLE_DUPLICATE]
    return result


def candidates_of(repo: Repository, row: InvoiceRow) -> list[SevdeskCandidate]:
    """Alle offenen ähnlichen Treffer einer Rechnung (Detailseite), beste zuerst."""
    similar = sorted(
        (m for m in row.matches if m.kind == MatchKind.SIMILAR),
        key=lambda m: (-(m.score or 0.0), m.voucher_id),
    )
    return [
        SevdeskCandidate(
            match=m,
            voucher=repo.get_voucher(m.voucher_id),
            url=SEVDESK_VOUCHER_URL.format(id=m.voucher_id),
        )
        for m in similar
    ]


def invoice_filters(sevdesk: str | None, q: str | None):
    """SevDesk-Status (ungültiger Wert gilt als nicht gesetzt) und Suchtext der Übersicht."""
    status_enum = None
    if sevdesk:
        try:
            status_enum = SevdeskStatus(sevdesk)
        except ValueError:
            status_enum = None
    return status_enum, (q or None)


def invoice_sort(sort: str | None, direction: str | None) -> tuple[str, bool]:
    """Validiert Sortierspalte (Whitelist) und -richtung; Default: Datum absteigend."""
    key = sort if sort in Repository.INVOICE_SORT_COLUMNS else "date"
    descending = (direction or "desc").lower() != "asc"
    return key, descending


def truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "on", "yes")


def overview_context(
    repo: Repository,
    settings: Settings,
    sync: PaperlessSync,
    *,
    sevdesk: str | None,
    q: str | None,
    ctx: str | None,
    open_: str | None,
    dup: str | None,
    review: str | None,
    sort: str | None,
    dir: str | None,
    doc: int | None = None,
    paid: bool | None = None,
    limit: int | None = None,
    offset: int = 0,
    zahlart: str | None = None,
) -> dict:
    """Gemeinsamer Kontext von Seite und Fragment der Export-Übersicht.

    Beide Endpunkte rendern dasselbe Partial; ein Schlüssel, den nur die Seite lieferte,
    ließe das Fragment (SSE-Refresh) anders aussehen als die Seite. Deshalb EIN Aufbau.
    Einstufung und Abgleich entstehen einmal je Aufruf aus SQLite für die geladene Menge
    (`build_rows`); es gibt keinen Paperless-/SevDesk-/KI-Aufruf.

    Reine Funktion ohne `Request` (Change app-schnittstelle-alltag D2): Web und App-Schnittstelle
    rufen sie mit denselben Parametern auf, damit Filter und Sortierung gleich bleiben.
    `paid` (nur die App-Schnittstelle) filtert nach „überwiesen“ als SQL-Bedingung vor der
    Obergrenze; das Web ruft ohne ihn auf. `limit` und `truncated` melden die Obergrenze.
    `limit` und `offset` (nur die App-Schnittstelle, Change ios-alltag D8) blättern: Mit
    `limit` lädt die Funktion `limit + 1` Zeilen ab `offset` und schneidet die letzte ab,
    `truncated` ist dann genau wahr, wenn weitere folgen. Ohne `limit` bleibt es bei der
    festen Obergrenze des Webs.

    `zahlart=offen` („Zu überweisen“, Change zahlart-erkennen D9) filtert als SQL-Bedingung
    auf Überweisung und unbekannt, nicht überwiesen. Ohne eigene Sortierung gilt dann die
    Fälligkeit aufsteigend, leere Fälligkeit zuletzt.
    """
    status_enum, search = invoice_filters(sevdesk, q)
    sort_key, descending = invoice_sort(sort, dir)
    sort_explicit = sort in Repository.INVOICE_SORT_COLUMNS
    payment_open = (zahlart or "").strip().lower() == "offen"
    if payment_open and not sort_explicit:
        sort_key, descending = "due_date", False
    filters = OverviewFilters(
        ctx_it=(ctx or "").lower() == "it",
        open_only=truthy(open_),
        duplicate=truthy(dup),
        review=truthy(review),
        payment_open=payment_open,
    )
    filtered = bool(status_enum or search or filters.active)

    # „zu prüfen“ ist ein Status: als SQL-Filter, damit die Obergrenze nicht davor greift.
    # Kollidiert er mit einem anderen gewählten Status, ist die Schnittmenge leer.
    sql_status = status_enum
    empty = False
    if filters.review:
        if sql_status is None:
            sql_status = SevdeskStatus.REVIEW
        elif sql_status != SevdeskStatus.REVIEW:
            empty = True
    items = []
    paged = limit is not None
    if limit is None:
        limit = FILTERED_LIMIT if filters.needs_python else UNFILTERED_LIMIT
    if not empty:
        items = repo.list_invoices(
            sevdesk_status=sql_status,
            search=search,
            sort=sort_key,
            descending=descending,
            limit=limit + 1 if paged else limit,
            offset=offset,
            paid=paid,
            payment_open=payment_open,
        )
    # Mit Blättern ist `truncated` exakt (eine Zeile mehr geladen); sonst gilt die Obergrenze.
    truncated = len(items) > limit if paged else len(items) >= limit
    items = items[:limit]
    option = sync.recipient_option_available(settings.sevdesk_context_label)
    overview = build_rows(
        repo,
        items,
        context_label=settings.sevdesk_context_label,
        threshold=settings.sevdesk_context_min_confidence,
        option_available=option,
    )
    rows = apply_filters(overview.rows, filters)

    params = {
        "q": q or "",
        "sevdesk": sevdesk or "",
        "ctx": "it" if filters.ctx_it else "",
        "open": "1" if filters.open_only else "",
        "dup": "1" if filters.duplicate else "",
        "review": "1" if filters.review else "",
    }
    if payment_open:
        params["zahlart"] = "offen"
    filter_query = urlencode({k: v for k, v in params.items() if v})
    page_query = urlencode(
        {
            **{k: v for k, v in params.items() if v},
            "sort": sort_key,
            "dir": "desc" if descending else "asc",
        }
    )
    return {
        "rows": rows,
        "limit": limit,
        # Die Obergrenze hat gegriffen: es kann weitere Treffer geben.
        "truncated": truncated,
        "offset": offset,
        "filters": params,
        "filter_query": filter_query,
        "page_query": page_query,
        "filtered": filtered,
        "sort": {"key": sort_key, "dir": "desc" if descending else "asc"},
        # Nur eine vom Nutzer gewählte Sortierung wandert in die Formulare (sonst der Standard).
        "sort_explicit": sort_explicit,
        "feature_sync": settings.feature_paperless_sync,
        "feature_sevdesk": settings.feature_sevdesk_export,
        "sevdesk_enabled": sync.sevdesk_enabled,
        "context_label": settings.sevdesk_context_label,
        "context_threshold": settings.sevdesk_context_min_confidence,
        "sync_state": overview.sync_state,
        "sync_available": overview.sync_available,
        "option_missing": option is False,
        # Seitenleiste: nur mit Paperless-Anbindung; ``current_doc`` markiert die Zeile.
        "panel_enabled": sync.view_enabled,
        "current_doc": doc,
    }
