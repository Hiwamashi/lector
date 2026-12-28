"""FastAPI-App: Web-UI, interne API, SSE-Stream und Hintergrund-Worker (siehe PRD §4.1, §5).

Ein Prozess bedient UI/API; im Lifespan wird der Worker gestartet, der Watch-Folder, Queue,
Retry und Retention betreut. Live-Updates laufen über Server-Sent Events.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import logging
import re
import tempfile
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import escape as html_escape
from pathlib import Path
from typing import Annotated, BinaryIO
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import httpx
from fastapi import Depends, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import detection
from .api import (
    ApiError,
    api_error_handler,
    api_internal_error_handler,
    api_validation_handler,
    paperless_unavailable_response,
)
from .api import router as api_router
from .api_invoices import router as api_invoices_router
from .api_paperless import router as api_paperless_router
from .auth import (
    AuthMiddleware,
    SecurityHeadersMiddleware,
    auth_active,
    safe_next,
)
from .config import (
    ConfigurationRejectedError,
    Settings,
    get_settings_and_problems,
    load_session_secret,
    warn_auth_proxy_config,
)
from .dateiauslieferung import (
    _ORIGINAL_DOWNLOAD_TYPES,
    _ORIGINAL_PREVIEW_TYPES,
    _ORIGINAL_STATUSES,
    _PREVIEW_HEADERS,
    _PREVIEW_TYPE_RE,
    _attachment_disposition,
    _locate_original_sync,
)
from .decisions import DecisionResult, discard_document, release_document
from .events import EventBus
from .fileops import sanitize_upload_filename, store_upload
from .girocode import PaymentData, qr_svg
from .invoice_overview import (
    SEVDESK_VOUCHER_URL,
    InvoiceRow,
    build_rows,
    candidates_of,
    overview_context,
)
from .invoice_overview import truthy as _truthy
from .masterdata_candidates import CorrEntry, sort_groups
from .masterdata_kinds import CORRESPONDENT, KINDS, KINDS_BY_SLUG, MasterKind
from .masterdata_merge import (
    MasterdataMergeService,
    MergeError,
    superuser_message,
)
from .mcp.server import create_runtime as create_mcp_runtime
from .mcp.server import mcp_routes
from .models import (
    ContextSource,
    DocStatus,
    DocType,
    EventType,
    GiroStatus,
    InvoiceEventType,
    PaperlessLink,
    RecipientStatus,
    SevdeskStatus,
)
from .ocr import get_adapter
from .oidc import InvalidLogin, OidcClient, OidcError, PlatformUnreachable
from .oidc_flow import (
    APP_REDIRECT,
    STATE_COOKIE,
    STATE_COOKIE_MAX_AGE,
    STATE_COOKIE_PATH,
    app_error_redirect,
    client_ip,
    new_flow_state,
    read_state_cookie,
    same_secret,
    sign_state_cookie,
)
from .paperless_link import PaperlessLinker
from .paperless_sync import (
    ARCHIVE_SORTS,
    EditView,
    MatchDecision,
    MetadataError,
    MetadataForm,
    PaperlessSync,
    _parse_paperless_date,
)
from .recovery import resolve_stale_processing
from .repository import Repository
from .sevdesk_export_checks import ExportStatus
from .sevdesk_matching import MatchState
from .web_agents import router as agents_router
from .worker import Worker
from .zahlart import PAYMENT_LABELS, PAYMENT_METHODS
from .zeit import ortszeit

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("lector.main")


class _RedactCallbackQuery(logging.Filter):
    """Kürzt in der Zugriffszeile von uvicorn die Anfrage `/login/callback?code=…&state=…`
    auf den Pfad: Code und `state` der Plattform-Anmeldung gehören nicht ins Protokoll
    (plattform-anmeldung D10)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path, sep, _query = args[2].partition("?")
            if sep and path == "/login/callback":
                record.args = (*args[:2], f"{path}?…", *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactCallbackQuery())

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


STATUS_LABELS = {
    DocStatus.PENDING: "Wartet",
    DocStatus.PROCESSING: "In Arbeit",
    DocStatus.BLOCKED: "Angehalten",
    DocStatus.DONE: "Fertig",
    DocStatus.SKIPPED_ERECHNUNG: "E-Rechnung",
    # "Fehler" las sich wie ein Zaehler von Fehlern; gemeint ist der Endzustand.
    DocStatus.FAILED: "Fehlgeschlagen",
}


# Zustand der Verknüpfung mit Paperless (Spalte „Paperless“, Kopf der Vorgangsansicht).
# `None` am Vorgang (kein Ergebnis, noch nicht betrachtet) zeigt die Oberfläche als „—“.
PAPERLESS_LINK_LABELS = {
    PaperlessLink.PENDING: "wartet",
    PaperlessLink.LINKED: "verknüpft",
    PaperlessLink.LINKED_BY_NAME: "verknüpft",
    PaperlessLink.NOT_FOUND: "nicht gefunden",
    PaperlessLink.MISSING: "nicht mehr vorhanden",
}


# Anzeigenamen fuer Werte, die sonst roh aus der Datenbank in der Oberflaeche stuenden.
# Unbekannte Werte fallen auf den Rohwert zurueck, statt leer zu erscheinen.
DOC_TYPE_LABELS = {
    DocType.PDF: "PDF",
    DocType.TIFF: "TIFF",
    DocType.IMAGE: "Bild",
    DocType.ERECHNUNG_XML: "E-Rechnung (XML)",
    DocType.ERECHNUNG_PDF: "E-Rechnung (PDF)",
}

EVENT_LABELS = {
    EventType.DETECTED: "Erkannt",
    EventType.PREPROCESSING: "Vorverarbeitung",
    EventType.OCR_CHUNK: "Texterkennung",
    EventType.BUILT_PDF: "PDF erstellt",
    EventType.MOVED_TO_CONSUME: "An Paperless übergeben",
    EventType.RETRY_SCHEDULED: "Neuer Versuch geplant",
    EventType.SKIPPED_ERECHNUNG: "E-Rechnung durchgereicht",
    EventType.BLOCKED: "Angehalten",
    EventType.RELEASED: "Freigegeben",
    EventType.DISCARDED: "Verworfen",
    EventType.FAILED: "Fehlgeschlagen",
    EventType.DONE: "Fertig",
    InvoiceEventType.SYNCED: "Synchronisiert",
    InvoiceEventType.GIRO_EXTRACTED: "Zahldaten erkannt",
    InvoiceEventType.GIRO_EDITED: "Zahldaten bearbeitet",
    InvoiceEventType.SEVDESK_QUEUED: "Für SevDesk vorgemerkt",
    InvoiceEventType.SEVDESK_EXPORTED: "Nach SevDesk exportiert",
    InvoiceEventType.SEVDESK_FAILED: "SevDesk-Export fehlgeschlagen",
    InvoiceEventType.WRITTEN_BACK: "Nach Paperless zurückgeschrieben",
    InvoiceEventType.WRITE_BACK_FAILED: "Rückschrieb fehlgeschlagen",
    InvoiceEventType.MARKED_PAID: "Überweisung",
    InvoiceEventType.SEVDESK_REVIEW: "Zu prüfen",
    InvoiceEventType.SEVDESK_DISMISSED: "Prüffall verworfen",
    InvoiceEventType.MATCH_CONFIRMED: "Beleg bestätigt",
    InvoiceEventType.MATCH_REJECTED: "Beleg als anderer markiert",
    InvoiceEventType.VOUCHERS_SYNCED: "SevDesk-Belege abgerufen",
}

# Herkunft der Zahlart (Change zahlart-erkennen), nicht zu verwechseln mit der der Zahldaten.
PAYMENT_METHOD_SOURCE_LABELS = {
    "einvoice": "aus E-Rechnung",
    "text": "aus dem Text erkannt",
    "manual": "von Hand",
    "paperless": "aus Paperless",
}

PAYMENT_SOURCE_LABELS = {
    "ocr": "Aus dem Dokumenttext",
    "einvoice": "Aus der E-Rechnung",
    "manual": "Von Hand eingetragen",
    "error": "Nicht ermittelbar",
}


def _is_overdue(inv) -> bool:
    """Fällig vor heute, noch zu überweisen (Überweisung oder unbekannt) und nicht überwiesen."""
    if inv.due_date is None or inv.paid:
        return False
    if inv.payment_method not in ("ueberweisung", "unbekannt"):
        return False
    return inv.due_date < ortszeit(datetime.now(UTC)).date()


def _label(mapping: dict) -> Callable[[object], str]:
    def lookup(value: object) -> str:
        if value is None or value == "":
            return "—"
        return mapping.get(value, str(value))

    return lookup


def _fmt_amount(value: float | None, currency: str | None = None) -> str:
    """Betrag in deutscher Schreibweise: ``1.240,50 EUR``."""
    if value is None:
        return "—"
    text = f"{value:,.2f}".translate(str.maketrans(",.", ".,"))
    return f"{text} {currency}" if currency else text


def _fmt_amount_input(value: float | None) -> str:
    """Betrag fuers Eingabefeld: Komma, ohne Tausenderpunkt — ``_parse_amount`` liest
    einen Tausenderpunkt sonst als Dezimaltrenner."""
    return "" if value is None else f"{value:.2f}".replace(".", ",")


def _fmt_percent(value: float | None) -> str:
    """Konfidenz als ganze Prozent: ``0,95`` -> ``95 %``."""
    return "—" if value is None else f"{round(value * 100)} %"


def _fmt_score(value: float | None) -> str:
    """Score mit Komma: ``0.874`` -> ``0,87``."""
    return "—" if value is None else f"{value:.2f}".replace(".", ",")


def _ctx_source_label(assessment) -> str:
    """Quelle einer Einstufung für die Zeile: „Empfänger“, „Korrespondent 3/3“, „KI“."""
    source = assessment.source
    if source == ContextSource.RECIPIENT:
        return "Empfänger"
    if source == ContextSource.CORRESPONDENT:
        # detail beginnt mit „<n>/<n> …“ (siehe context_classification).
        ratio = (assessment.detail or "").split(" ", 1)[0]
        return f"Korrespondent {ratio}".strip()
    if source == ContextSource.LLM:
        return "KI"
    return ""


def _voucher_url(voucher_id: str) -> str:
    """Link auf einen Beleg in SevDesk."""
    return SEVDESK_VOUCHER_URL.format(id=quote(str(voucher_id), safe=""))


def _fmt_iso_date(value: str | None) -> str:
    """``2026-10-03`` (Belegdatum aus dem Abzug) -> ``03.10.2026``."""
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(value[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return value


def _ctx_label(row: InvoiceRow, context_label: str) -> str:
    """Bucket-Kennzeichnung der Zeile; „IT-Consulting“ trägt das konfigurierte Label."""
    if row.assessment.source == ContextSource.UNAVAILABLE:
        return CONTEXT_UNAVAILABLE_LABEL
    if row.bucket == "it":
        return context_label
    return CONTEXT_BUCKET_LABELS[row.bucket]


def _fmt_dt(value: datetime | None) -> str:
    if value is None:
        return "—"
    return ortszeit(value).strftime("%d.%m.%Y %H:%M")


def _fmt_date(value: datetime | date | None) -> str:
    if value is None:
        return "—"
    if not isinstance(value, datetime):  # reines Datum (Fälligkeit): keine Zeitzone
        return value.strftime("%d.%m.%Y")
    return ortszeit(value).strftime("%d.%m.%Y")


def _fmt_iso_dt(value: str | None) -> str:
    """ISO-Zeitstempel aus Paperless (``2026-03-04T10:15:00+01:00``) in Ortszeit."""
    return _fmt_dt(_parse_paperless_date(value))


SEVDESK_LABELS = {
    SevdeskStatus.NONE: "—",
    SevdeskStatus.QUEUED: "Vorgemerkt",
    SevdeskStatus.EXPORTING: "Wird exportiert",
    SevdeskStatus.EXPORTED: "Exportiert",
    SevdeskStatus.FAILED: "Fehlgeschlagen",
    SevdeskStatus.UNCERTAIN: "Unklar – prüfen",
    SevdeskStatus.REVIEW: "Zu prüfen",
    SevdeskStatus.DISMISSED: "Verworfen",
}

# Export-Übersicht: Kontext-Einstufung (Bucket), Abgleich mit SevDesk, Ergebnis des
# Mehrfachexports. Die Zeile „Kontext“ nennt zusätzlich Konfidenz und Quelle (siehe
# `_ctx_source_label`).
CONTEXT_BUCKET_LABELS = {
    "it": "IT-Consulting",
    "unsure": "Unsicher",
    "not_it": "Nicht IT-Consulting",
    "unknown": "Nicht eingeschätzt",
}
CONTEXT_UNAVAILABLE_LABEL = "Nicht einstufbar"

MATCH_STATE_LABELS = {
    MatchState.UNAVAILABLE: "Abgleich nicht verfügbar",
    MatchState.IN_SEVDESK: "In SevDesk",
    MatchState.MISSING_IN_SEVDESK: "Beleg in SevDesk nicht gefunden",
    MatchState.POSSIBLE_DUPLICATE: "Mögliche Dublette",
    MatchState.NO_AMOUNT: "Ohne Betrag nicht prüfbar",
    MatchState.NO_MATCH: "Kein Treffer",
}

EXPORT_RESULT_LABELS = {
    ExportStatus.EXPORTED: "Exportiert",
    ExportStatus.SKIPPED: "Übersprungen",
    ExportStatus.BLOCKED: "Übersprungen",
    ExportStatus.NEEDS_CONFIRMATION: "Übersprungen",
    ExportStatus.FAILED: "Fehlgeschlagen",
    ExportStatus.UNCERTAIN: "Unklar – prüfen",
}

GIRO_LABELS = {
    GiroStatus.NONE: "—",
    GiroStatus.READY: "Bereit",
    GiroStatus.EDITED: "Bearbeitet",
    GiroStatus.FAILED: "Unvollständig",
}


def _payment_from_invoice(inv) -> PaymentData:
    return PaymentData(
        creditor_name=inv.creditor_name,
        iban=inv.iban,
        bic=inv.bic,
        amount=inv.amount,
        currency=inv.currency,
        purpose=inv.purpose,
    )


def _giro_svg(inv) -> str | None:
    payment = _payment_from_invoice(inv)
    if not payment.is_payable:
        return None
    try:
        return qr_svg(payment)
    except ValueError:
        return None


def _parse_amount(value: str | None) -> float | None:
    if not value:
        return None
    cleaned = value.strip().replace(" ", "").replace(",", ".")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


RECIPIENT_STATUS_LABELS = {
    RecipientStatus.NONE: "",
    RecipientStatus.SUGGESTED: "Vorschlag",
    RecipientStatus.APPLIED: "Gesetzt",
    RecipientStatus.UNKNOWN: "Unklar",
}

# Fuers `accept`-Attribut des Datei-Feldes im Upload-Formular: sortiert, damit das
# gerenderte HTML stabil bleibt — `detection.SUPPORTED_SUFFIXES` ist ein `set` und seine
# Reihenfolge schwankt zwischen Laeufen. Ersetzt nicht die serverseitige Pruefung in
# `upload()`, filtert im Dateidialog nur vor.
UPLOAD_ACCEPT = ",".join(sorted(detection.SUPPORTED_SUFFIXES))


STATIC_DIR = BASE_DIR / "static"


def static_url(name: str) -> str:
    """URL einer statischen Datei mit Inhalts-Fingerabdruck (``?v=…``).

    Ohne diesen Zusatz liefert Starlette ``/static/app.css`` zwar mit ``ETag`` und
    ``Last-Modified`` aus, aber **ohne** ``Cache-Control``. Browser wenden dann
    heuristisches Caching an (RFC 9111 §4.2.2) und benutzen die alte Datei stundenlang
    weiter, ohne zu revalidieren. Nach einem Deploy sieht der Anwender dadurch frisches
    HTML mit altem CSS/JS — die Ursache dafuer, dass Fixes an ``app.js`` scheinbar
    wirkungslos blieben und der Fortschrittsbalken unsichtbar war.

    Der Fingerabdruck wird beim ersten Zugriff aus dem Dateiinhalt gebildet und im
    Prozess gehalten: Ein neues Image bedeutet einen neuen Prozess und damit eine neue
    URL, eine unveraenderte Datei behaelt ihre URL (und bleibt im Cache nutzbar).
    """
    if name not in _static_versions:
        try:
            digest = hashlib.sha256((STATIC_DIR / name).read_bytes()).hexdigest()[:10]
        except OSError:
            # Fehlende Datei nicht zum Startfehler machen — ohne Fingerabdruck ausliefern.
            digest = ""
        _static_versions[name] = digest
    version = _static_versions[name]
    return f"/static/{name}?v={version}" if version else f"/static/{name}"


_static_versions: dict[str, str] = {}


templates.env.filters["fmt_dt"] = _fmt_dt
templates.env.filters["fmt_date"] = _fmt_date
templates.env.filters["fmt_iso_dt"] = _fmt_iso_dt
templates.env.filters["fmt_amount"] = _fmt_amount
templates.env.filters["fmt_percent"] = _fmt_percent
templates.env.filters["fmt_score"] = _fmt_score
templates.env.filters["ctx_source_label"] = _ctx_source_label
templates.env.filters["ctx_label"] = _ctx_label
templates.env.filters["voucher_url"] = _voucher_url
templates.env.filters["fmt_iso_date"] = _fmt_iso_date
templates.env.filters["fmt_amount_input"] = _fmt_amount_input
templates.env.filters["doc_type_label"] = _label(DOC_TYPE_LABELS)
templates.env.filters["event_label"] = _label(EVENT_LABELS)
templates.env.filters["payment_source_label"] = _label(PAYMENT_SOURCE_LABELS)
templates.env.filters["payment_method_source_label"] = _label(PAYMENT_METHOD_SOURCE_LABELS)
templates.env.filters["payment_label"] = _label(PAYMENT_LABELS)
templates.env.filters["is_overdue"] = _is_overdue
templates.env.globals["payment_labels"] = PAYMENT_LABELS
templates.env.globals["status_labels"] = STATUS_LABELS
templates.env.globals["paperless_link_labels"] = PAPERLESS_LINK_LABELS
templates.env.globals["sevdesk_labels"] = SEVDESK_LABELS
templates.env.globals["giro_labels"] = GIRO_LABELS
templates.env.globals["context_bucket_labels"] = CONTEXT_BUCKET_LABELS
templates.env.globals["match_state_labels"] = MATCH_STATE_LABELS
templates.env.globals["recipient_status_labels"] = RECIPIENT_STATUS_LABELS
templates.env.globals["static_url"] = static_url

# Anzeigenamen der Archiv-Sortierungen (Werte siehe paperless_sync.ARCHIVE_SORTS).
ARCHIVE_SORT_LABELS = {
    "-created": "Datum, neueste zuerst",
    "created": "Datum, älteste zuerst",
    "-added": "Zuletzt hinzugefügt",
    "title": "Titel A–Z",
}


def _auth_user(request: Request) -> str | None:
    """Angemeldeter Nutzername für die Topbar; ``None`` im Modus `none` und ohne Sitzung."""
    session = request.scope.get("session")
    return session.get("user") if session else None


templates.env.globals["auth_user"] = _auth_user


def _archive_enabled(request: Request) -> bool:
    """Ob die Navigation das Archiv zeigt: nur mit Paperless-Anbindung (``view_enabled``)."""
    sync = getattr(request.app.state, "sync", None)
    return bool(sync and sync.view_enabled)


templates.env.globals["archive_enabled"] = _archive_enabled


def _agents_enabled(request: Request) -> bool:
    """Ob die Navigation „Agenten“ zeigt: nur mit `FEATURE_AGENT_MCP`."""
    settings = getattr(request.app.state, "settings", None)
    return bool(settings and settings.feature_agent_mcp)


templates.env.globals["agents_enabled"] = _agents_enabled


def _reject_startup(problems: list[str]) -> None:
    """Bricht den Start ab: protokolliert alle Beanstandungen zuerst als zusammenhängenden
    Block über `log.error`, wirft danach die Ausnahme. Trüge nur die Ausnahme die Meldung,
    erschiene sie lediglich als Teil eines Tracebacks zwischen Starlette- und
    uvicorn-Rahmen — die eigene Protokollzeile steht davor und ist die erste Zeile, die man
    beim Lesen von `docker logs` findet (design.md D3).

    Formatiert den Block nicht selbst — `ConfigurationRejectedError` trägt Kopfzeile und
    Block bereits in ihrer Nachricht, `log.error("%s", err)` gibt sie byte-identisch aus."""
    err = ConfigurationRejectedError(problems)
    log.error("%s", err)
    raise err


def _check_writable_paths(settings: Settings) -> list[str]:
    """Schreibprobe für die vier Arbeitsordner und das Verzeichnis von `DB_PATH`: legt in
    jedem tatsächlich eine Datei an und entfernt sie wieder, statt `os.access` zu befragen.

    Der Prozess läuft im Container als root, und `os.access` beantwortet die Frage für
    root fast immer mit 'ja' — auch auf einem schreibgeschützt eingehängten Volume. Gegen
    falsche Berechtigungen hilft das als root ohnehin nicht; der Fall, den diese Probe
    fängt, ist der falsch eingehängte Ordner (`:ro`, fehlendes Volume, vollgelaufenes
    Volume) — und das ist der Fall, der im Compose-Stack passiert (design.md D4)."""
    directories = {
        "WATCH_DIR": settings.watch_dir,
        "CONSUME_DIR": settings.consume_dir,
        "PROCESSED_DIR": settings.processed_dir,
        "ERROR_DIR": settings.error_dir,
        "Verzeichnis von DB_PATH": settings.db_path.parent,
    }
    problems: list[str] = []
    for env_name, directory in directories.items():
        try:
            # Präfix bewusst "._" statt nur ".": CONSUME_DIR ist der Ordner, den
            # Paperless überwacht, und dessen Standard-CONSUMER_IGNORE_PATTERNS enthält
            # "._*", aber nicht ".lector-*". Die Probedatei ist zwar nach Mikrosekunden
            # wieder weg, aber dieses Präfix hält sie auch dann aus Paperless' Wahr-
            # nehmung heraus, falls ihr Verschwinden je verzögert wird — nicht
            # zurückkürzen.
            with tempfile.NamedTemporaryFile(dir=directory, prefix="._lector-schreibprobe-"):
                pass
        except OSError as exc:
            problems.append(f"{env_name} ({directory}) ist nicht beschreibbar: {exc}")
    return problems


@asynccontextmanager
async def lifespan(app: FastAPI):
    # get_settings_and_problems() fängt auch einen Typfehler beim Konstruieren ab (z.B.
    # RETRY_MAX=abc) und mischt dessen Beanstandung mit denen von validate_settings() in
    # EINE Liste — sonst würde ein Typfehler eine gleichzeitig leere Pflichtangabe
    # verdecken und erst nach einem zweiten Neustart sichtbar (app/config.py).
    settings, problems = get_settings_and_problems()
    if problems:
        _reject_startup(problems)
    if settings is None:
        # Laut Vertrag von get_settings_and_problems() (app/config.py) unerreichbar: eine
        # leere Beanstandungsliste bedingt dort in jedem Zweig ein echtes Settings-Objekt.
        # Ein `assert` wäre unter `python -O` wirkungslos — dieser Zweig muss auch dann
        # greifen, sollte der Vertrag künftig doch einmal brechen.
        raise AssertionError(
            "get_settings_and_problems() lieferte kein Settings-Objekt trotz leerer "
            "Beanstandungsliste"
        )
    settings.ensure_dirs()
    problems = _check_writable_paths(settings)
    if problems:
        _reject_startup(problems)
    warn_auth_proxy_config(settings)
    # Nur im Anmeldemodus (`oidc`) ein Wert (nur dann entsteht `session.key`).
    app.state.session_secret = load_session_secret(settings)
    # Ein Client je App, damit Discovery und JWKS (1 h) wirken; Tests ersetzen ihn durch einen
    # mit Transport. Zustand der Anmeldung (begonnene App-Anmeldungen, Einmalcodes) nur im RAM.
    app.state.oidc = OidcClient.from_settings(settings) if settings.auth_mode == "oidc" else None
    for name, value in new_flow_state().items():
        setattr(app.state, name, value)
    bus = EventBus()
    repo = Repository(settings.db_path, notifier=bus.publish_threadsafe)
    # Sitzungen anderer Herkunft verfallen beim Moduswechsel (D6); bei `none` alle.
    foreign = repo.delete_web_sessions_not_from(
        settings.auth_mode if settings.auth_mode != "none" else None
    )
    if foreign:
        log.info(
            "%s Web-Sitzung(en) anderer Herkunft beim Start entfernt (AUTH_MODE=%s)",
            foreign,
            settings.auth_mode,
        )
    purged = repo.purge_web_sessions()
    if purged:
        log.info("%s abgelaufene Web-Sitzung(en) beim Start entfernt", purged)
    stale = repo.reset_stale_exports()
    if stale:
        log.warning("%s verwaiste SevDesk-Exporte auf 'uncertain' zurückgesetzt", stale)
    resolved = resolve_stale_processing(repo, settings)
    if resolved:
        log.warning("%s unterbrochene Vorgänge nach Neustart aufgelöst", resolved)
    adapter = get_adapter(settings)
    sync = PaperlessSync(settings, repo)
    linker = PaperlessLinker(settings, repo)
    worker = Worker(settings, repo, adapter, bus, paperless_sync=sync, paperless_link=linker)
    app.state.settings = settings
    app.state.repo = repo
    app.state.bus = bus
    app.state.sync = sync
    # Ein Dienst je Prozess: Die Sperre gegen parallele Zusammenführungen hängt an der Instanz.
    app.state.correspondent_merge = MasterdataMergeService.from_sync(sync)
    app.state.paperless_link = linker
    app.state.worker = worker
    # MCP-Zugang für Agenten (agenten-mcp-zugang): ohne Schalter keine Laufzeit, /mcp → 404.
    app.state.mcp = create_mcp_runtime(settings) if settings.feature_agent_mcp else None
    await worker.start()
    try:
        async with AsyncExitStack() as stack:
            if app.state.mcp is not None:
                await stack.enter_async_context(app.state.mcp.manager.run())
            yield
    finally:
        await worker.stop()
        # Ein laufender Empfänger-Batch muss VOR repo.close() enden — sonst könnte der
        # Hintergrund-Task bei einem SIGTERM mitten im Lauf auf die bereits geschlossene
        # SQLite-Verbindung zugreifen.
        await sync.shutdown()
        repo.close()


# Keine automatische Schnittstellenbeschreibung (/docs, /redoc, /openapi.json), in keinem Modus.
app = FastAPI(
    title="Lector", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)
# Beide Middlewares sind immer eingehängt; die Zugangsprüfung entscheidet pro Anfrage am
# Zustand aus dem Lifespan (siehe auth.auth_context). Zuletzt eingehängt = ganz außen: Die
# Schutz-Header liegen damit auch auf 401/303/403 der Zugangsprüfung.
app.add_middleware(AuthMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
# App-Schnittstelle unter /api/ (ios-app D1): Router plus JSON-Fehlerbehandlung. Die
# Validierungsantwort wird nur unter /api/ ersetzt, sonst bleibt FastAPIs Standard.
app.include_router(api_router)
app.include_router(api_paperless_router)
app.include_router(api_invoices_router)
app.include_router(agents_router)  # Seite /agenten (agenten-mcp-zugang D8); 404 ohne Schalter
app.router.routes.extend(mcp_routes())
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, api_validation_handler)
app.add_exception_handler(Exception, api_internal_error_handler)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

@app.exception_handler(httpx.HTTPError)
async def paperless_unavailable(request: Request, exc: httpx.HTTPError) -> Response:
    """Faengt jeden fehlgeschlagenen Paperless-Aufruf ab, der bis zur Route durchschlaegt.

    Typischer Fall: Der Compose-Stack startet und Paperless ist noch nicht bereit — dann
    liefert httpx einen ConnectError. Ohne diesen Handler sieht der Anwender einen
    Internal Server Error samt Stacktrace, obwohl schlicht ein Dienst fehlt.

    Fragmente (per fetch nachgeladen) bekommen bewusst nur einen kurzen Hinweis statt einer
    kompletten Seite: Ihr Inhalt wird per innerHTML eingesetzt: eine ganze Fehlerseite
    wuerde die Tabelle zerschiessen.
    """
    log.warning("Paperless nicht erreichbar (%s): %s", request.url.path, exc)
    if request.url.path.startswith("/api/"):
        return paperless_unavailable_response()
    hinweis = (
        "Paperless ist derzeit nicht erreichbar. Laeuft der Container schon? "
        "Beim Start des Stacks dauert es einen Moment, bis Paperless antwortet."
    )
    if request.url.path.startswith("/fragment/"):
        return HTMLResponse(f'<p class="alert">{hinweis}</p>', status_code=503)
    return templates.TemplateResponse(
        request, "unavailable.html", {"hinweis": hinweis}, status_code=503
    )


def _parse_since(period: str | None) -> datetime | None:
    if period == "24h":
        return datetime.now(UTC) - timedelta(hours=24)
    if period == "7d":
        return datetime.now(UTC) - timedelta(days=7)
    if period == "30d":
        return datetime.now(UTC) - timedelta(days=30)
    return None


def _filters(status: str | None, q: str | None, period: str | None):
    status_enum = None
    if status:
        try:
            status_enum = DocStatus(status)
        except ValueError:
            status_enum = None
    return status_enum, (q or None), _parse_since(period)


def _health_status(
    worker: Worker, repo: Repository
) -> tuple[bool, dict[str, dict[str, str | None]]]:
    """Baut die Prüfungen des Health-Endpunkts aus den fertigen Zustandsauskünften von
    `Worker` (fünf Hintergrundarbeiten + Watchdog-Observer) und `Repository` (Datenbank)
    zusammen — rein lesend, keine der aufgerufenen Methoden verändert einen Zustand.

    Bewertet jede Prüfung über deren `state.healthy`-Eigenschaft, nicht durch einen
    eigenen Vergleich gegen einzelne Enum-Werte: `NOT_STARTED` (abgeschaltete
    Paperless-Schleife, Standardfall) und `BUSY` (benutzte, nicht kaputte Datenbank)
    gelten beide als gesund — die Bewertung liegt bewusst am Enum, nicht hier.
    """
    checks: dict[str, dict[str, str | None]] = {}
    healthy = True
    for status in (*worker.background_task_states(), worker.observer_state()):
        checks[status.name] = {"state": status.state.value, "error": status.error}
        healthy = healthy and status.state.healthy
    db_health = repo.check_health()
    checks["database"] = {"state": db_health.state.value, "error": db_health.error}
    healthy = healthy and db_health.state.healthy
    return healthy, checks


def _login_page(
    request: Request,
    *,
    message: str | None = None,
    status_code: int = 200,
    retry_url: str | None = None,
) -> HTMLResponse:
    """Rendert die Anmeldeseite: nur der Hinweis und der Link zum Neuversuch (`retry_url`,
    sonst `/login`). Ein Formular gibt es nicht, Passwörter nimmt Lector nicht an."""
    settings: Settings = request.app.state.settings
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "message": message,
            "insecure_hint": settings.session_cookie_secure and request.url.scheme == "http",
            "retry_url": retry_url,
        },
        status_code=status_code,
    )


# Hinweise der Plattform-Anmeldung (Modus `oidc`): Grund -> (Status, Text).
_PLATFORM_PROBLEMS = {
    "abgelehnt": (
        200,
        "Die Anmeldung wurde abgelehnt oder abgebrochen. Möglicherweise hat dieses Konto "
        "keinen Zugang zu Lector.",
    ),
    "nicht_erreichbar": (
        503,
        "Die Plattform-Anmeldung ist derzeit nicht erreichbar. Bitte später erneut versuchen.",
    ),
    "abgelaufen": (
        400,
        "Die Anmeldung ist abgelaufen oder wurde nicht über diese Seite begonnen. "
        "Bitte erneut anmelden.",
    ),
    "fehlgeschlagen": (
        401,
        "Die Anmeldung konnte nicht bestätigt werden. Bitte erneut versuchen.",
    ),
}


def _platform_problem(
    request: Request, reason: str, *, retry_url: str | None = None, clear_state: bool = False
) -> HTMLResponse:
    """Hinweisseite der Plattform-Anmeldung mit Link zum Neuversuch (keine Sitzung)."""
    status, message = _PLATFORM_PROBLEMS[reason]
    response = _login_page(request, message=message, status_code=status, retry_url=retry_url)
    response.headers["Cache-Control"] = "no-store"
    if clear_state:
        _clear_state_cookie(response)
    return response


def _clear_state_cookie(response: Response) -> None:
    response.delete_cookie(STATE_COOKIE, path=STATE_COOKIE_PATH)


def _normalized_host(netloc: str, scheme: str) -> str:
    """Host einer Adresse ohne Standard-Port, kleingeschrieben (für den Vergleich)."""
    host = netloc.strip().lower()
    default = {"https": ":443", "http": ":80"}.get(scheme, "")
    return host[: -len(default)] if default and host.endswith(default) else host


def _is_public_host(request: Request, settings: Settings) -> bool:
    """Stimmt der Host der Anfrage mit `LECTOR_PUBLIC_URL` überein (D3, D5)?"""
    public = urlsplit(settings.lector_public_url)
    return _normalized_host(request.headers.get("host", ""), public.scheme) == _normalized_host(
        public.netloc, public.scheme
    )


def _oidc_client(request: Request) -> OidcClient:
    return request.app.state.oidc


def _auth_routes_absent() -> Response:
    # Im Modus `none` gibt es keine Anmeldung: die Pfade existieren schlicht nicht.
    return Response("Not Found", status_code=404)


async def _begin_platform_login(request: Request, settings: Settings, next: str | None):
    """`GET /login` im Modus `oidc` (D3): erst zur öffentlichen Adresse, dann State-Cookie und
    302 zur Plattform; ist sie nicht erreichbar, eine Seite mit eigenem Grund."""
    target = safe_next(next)
    if not _is_public_host(request, settings):
        query = f"?next={quote(target, safe='')}" if target != "/" else ""
        return RedirectResponse(f"{settings.lector_public_url.rstrip('/')}/login{query}", 302)
    ip = client_ip(request)
    try:
        flow = await _oidc_client(request).authorization_request()
    except OidcError as exc:
        log.warning("Plattform-Anmeldung nicht möglich: ip=%s grund=%s", ip, exc)
        return _platform_problem(request, "nicht_erreichbar")
    log.info("Plattform-Anmeldung begonnen: ip=%s", ip)
    response = RedirectResponse(flow.url, status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        sign_state_cookie(
            request.app.state.session_secret,
            state=flow.state,
            nonce=flow.nonce,
            verifier=flow.code_verifier,
            next_url=target,
        ),
        max_age=STATE_COOKIE_MAX_AGE,
        path=STATE_COOKIE_PATH,
        httponly=True,
        # Lax (nicht Strict): Die Rückkehr von der Plattform ist eine cross-site-Navigation,
        # das Cookie muss dort mitgehen (D3). Es enthält nur Zufallswerte.
        samesite="lax",
        secure=settings.session_cookie_secure,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/login", response_class=HTMLResponse)
async def login_form(request: Request, next: str | None = Query(None)):
    if not auth_active(request):
        return _auth_routes_absent()
    if request.session.get("user"):
        return RedirectResponse("/", status_code=303)
    return await _begin_platform_login(request, request.app.state.settings, next)


@app.get("/login/callback", response_class=HTMLResponse)
async def login_callback(
    request: Request,
    code: str | None = Query(None),
    state: str | None = Query(None),
    error: str | None = Query(None),
):
    """Rückkehr von der Plattform (D3, D4): erkennt App-Anmeldungen an `state` im Speicher,
    sonst gilt die Prüfung gegen das State-Cookie des Browsers."""
    settings: Settings = request.app.state.settings
    if settings.auth_mode != "oidc":
        return _auth_routes_absent()
    repo: Repository = request.app.state.repo
    # Ungenutzte Einmalcodes verfallen mit ihrer Sitzung (D4: Sitzung ohne Schlüssel räumen).
    for expired in request.app.state.login_codes.purge():
        repo.delete_web_session(expired.sid)
    ip = client_ip(request)
    pending = request.app.state.pending_logins.take(state) if state else None
    if pending is not None:
        return await _finish_app_login(request, pending, code, error, ip)
    return await _finish_browser_login(request, code, state, error, ip)


async def _verified_identity(
    request: Request, code: str | None, verifier: str, nonce: str, ip: str
):
    """Tauscht den Code. Liefert `(Identity, None)` oder `(None, Grund)` mit dem Grund
    `nicht_erreichbar`/`fehlgeschlagen`; der Grund steht samt Ursache im Protokoll (nie Code,
    Token oder Geheimnis)."""
    if not code:
        log.warning("Plattform-Anmeldung fehlgeschlagen: ip=%s grund=kein Code", ip)
        return None, "fehlgeschlagen"
    try:
        return await _oidc_client(request).exchange_code(code, verifier, nonce), None
    except PlatformUnreachable as exc:
        log.warning("Plattform-Anmeldung nicht möglich: ip=%s grund=%s", ip, exc)
        return None, "nicht_erreichbar"
    except InvalidLogin as exc:
        log.warning("Plattform-Anmeldung fehlgeschlagen: ip=%s grund=%s", ip, exc)
        return None, "fehlgeschlagen"


async def _finish_browser_login(
    request: Request, code: str | None, state: str | None, error: str | None, ip: str
) -> Response:
    saved = read_state_cookie(request.app.state.session_secret, request.cookies.get(STATE_COOKIE))
    used = request.app.state.used_states
    if saved is None or not state or not same_secret(saved["state"], state) or state in used:
        log.warning("Plattform-Anmeldung abgewiesen: ip=%s grund=keine begonnene Anmeldung", ip)
        return _platform_problem(request, "abgelaufen", clear_state=True)
    used.put(state, None)  # jede begonnene Anmeldung nur einmal abschließen
    if error:
        log.warning("Plattform-Anmeldung abgelehnt: ip=%s fehler=%.60r", ip, error)
        return _platform_problem(request, "abgelehnt", clear_state=True)
    identity, reason = await _verified_identity(
        request, code, saved["verifier"], saved["nonce"], ip
    )
    if identity is None:
        return _platform_problem(request, reason, clear_state=True)
    repo: Repository = request.app.state.repo
    # Rotation wie bei der Anmeldung per Formular: immer eine neue sid.
    old_sid = request.session.get("sid")
    if old_sid:
        repo.delete_web_session(old_sid)
    request.session.clear()
    request.session["sid"] = repo.create_web_session(identity.username, auth_source="oidc")
    request.session["user"] = identity.username
    log.info("Plattform-Anmeldung erfolgreich: ip=%s nutzer=%r", ip, identity.username)
    # 200 mit Meta-Refresh statt 302 (D3): Das Strict-Sitzungs-Cookie geht in der cross-site-
    # Kette nicht mit; die Navigation ab dieser Seite ist same-site.
    response = templates.TemplateResponse(
        request, "login_weiter.html", {"target": safe_next(saved["next"])}
    )
    response.headers["Cache-Control"] = "no-store"
    _clear_state_cookie(response)
    return response


async def _finish_app_login(
    request: Request, pending, code: str | None, error: str | None, ip: str
) -> Response:
    """Abschluss einer App-Anmeldung. Jeder Fehler endet als 302 auf die Rückkehradresse der App
    mit `error=<grund>` (kein HTML im Anmeldefenster)."""
    if error:
        log.warning("App-Anmeldung über die Plattform abgelehnt: ip=%s fehler=%.60r", ip, error)
        return app_error_redirect("denied")
    identity, reason = await _verified_identity(request, code, pending.verifier, pending.nonce, ip)
    if identity is None:
        return app_error_redirect(
            "platform_unavailable" if reason == "nicht_erreichbar" else "failed"
        )
    repo: Repository = request.app.state.repo
    sid = repo.create_web_session(identity.username, auth_source="oidc")
    one_time, expired = request.app.state.login_codes.issue(sid, pending.challenge)
    for entry in expired:
        repo.delete_web_session(entry.sid)
    if one_time is None:
        # Speicher der Einmalcodes voll: nichts verdrängen, diese Anmeldung scheitert.
        repo.delete_web_session(sid)
        log.warning("App-Anmeldung abgewiesen: ip=%s grund=Einmalcodes voll", ip)
        return app_error_redirect("failed")
    log.info("App-Anmeldung über die Plattform erfolgreich: ip=%s nutzer=%r", ip, identity.username)
    response = RedirectResponse(f"{APP_REDIRECT}?{urlencode({'code': one_time})}", 302)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/logout")
async def logout(request: Request):
    if not auth_active(request):
        return _auth_routes_absent()
    # Nur die eigene Zeile löschen: auch jede Kopie des Cookies ist damit wertlos.
    sid = request.session.get("sid")
    if sid:
        repo: Repository = request.app.state.repo
        repo.delete_web_session(sid)
    request.session.clear()
    if request.app.state.settings.auth_mode == "oidc":
        return await _platform_logout_response(request)
    return RedirectResponse("/login", status_code=303)


async def _platform_logout_response(request: Request) -> Response:
    """Abmelden im Modus `oidc` (D8): 200-Seite mit Meta-Refresh und sichtbarem Link zur
    Abmeldeseite der Plattform (ohne `id_token_hint`). Ein 303 scheitert an der CSP
    (`form-action 'self'` gilt in Chromium auch für Weiterleitungen nach dem Absenden des
    Formulars), eine Erweiterung der Richtlinie ist deshalb nicht nötig. Ohne erreichbare
    Plattform (oder Endpunkt) die eigene Seite `Abgemeldet`. Nach `/login` wird bewusst nicht
    geleitet: Die Plattform-Sitzung würde sofort wieder anmelden."""
    try:
        target = await _oidc_client(request).end_session_endpoint()
    except OidcError as exc:
        log.warning("Abmeldeseite der Plattform nicht erreichbar: %s", exc)
        target = None
    response = templates.TemplateResponse(request, "abgemeldet.html", {"target": target})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/auth/status")
async def auth_status(request: Request):
    """Leichter Endpunkt für app.js: 204 angemeldet; ohne Sitzung antwortet schon die
    Zugangsprüfung mit 401. Im Modus `none` gibt es ihn nicht (404)."""
    if not auth_active(request):
        return _auth_routes_absent()
    return Response(status_code=204)


@app.get("/healthz")
async def healthz(request: Request) -> JSONResponse:
    """Meldet die tatsächliche Betriebsbereitschaft: je Hintergrundarbeit, Observer und
    Datenbank ein Eintrag in der Antwort. `200` nur wenn alle Prüfungen gesund sind,
    sonst `503` — nicht `500`, weil keine fehlerhafte Anfrage vorliegt, sondern eine
    vorübergehend fehlende Bereitschaft, und weil ein Container-Zustandstest ohnehin nur
    den Statuscode auswertet.

    Rein lesend: startet keine beendete Arbeit neu, stößt keinen Vorgang an und schreibt
    keinen Zustand. Prüft ausdrücklich nicht die Erreichbarkeit fremder Dienste
    (Texterkennung, Paperless, SevDesk) — nur die eigene Betriebsbereitschaft.
    """
    healthy, checks = _health_status(request.app.state.worker, request.app.state.repo)
    return JSONResponse(checks, status_code=200 if healthy else 503)


async def _list_panel_context(request: Request, kind: str, key: int | None) -> dict:
    """Kontext der Seitenleiste einer Liste bei ``?doc=<key>`` (Design D5).

    ``kind`` ist ``"paperless"`` (Schlüssel = Paperless-ID, Rechnungen und Empfänger) oder
    ``"document"`` (Schlüssel = Lector-Vorgangs-ID, Dokumente-Liste). Das Ergebnis wird
    flach in den Listenkontext gemischt; ein unbekannter Schlüssel lässt die Leiste zu. Ist
    Paperless nicht erreichbar, bleibt die Liste bedienbar und die Leiste zeigt einen Hinweis.
    """
    if key is None:
        return {}
    if kind == "document":
        ctx = await _document_context(request, key)
        if ctx is None:
            return {}
        return {
            **ctx,
            "panel_open": True,
            "panel_kind": "document",
            "panel_fragment": f"/fragment/documents/{key}",
        }
    fragment = f"/fragment/paperless/{key}"
    try:
        ctx = await _paperless_view_context(request, key)
    except httpx.HTTPError as exc:
        log.warning("Seitenleiste: Paperless nicht erreichbar (%s)", exc)
        return {
            "panel_open": True,
            "panel_kind": "paperless",
            "panel_fragment": fragment,
            "panel_page_url": f"/paperless/{key}",
            "panel_error": "Paperless ist derzeit nicht erreichbar. Die Liste bleibt bedienbar.",
        }
    if ctx is None:
        return {}
    return {**ctx, "panel_open": True, "panel_kind": "paperless", "panel_fragment": fragment}


@app.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    status: str | None = Query(None),
    q: str | None = Query(None),
    period: str | None = Query(None),
    doc: int | None = Query(None),
    paperless: str | None = Query(None),
    upload_ok: int | None = Query(None),
    # `list[str] = Query(...)` liesse sich nicht ohne Suppressions-Kommentar schreiben:
    # ruff (B008) lehnt bei Listen-Annotationen jeden Funktionsaufruf als Default ab, auch
    # `Query(None)` — anders als bei `str | None` oben. Die `Annotated`-Form (bereits fuer
    # `files` in `upload()` verwendet) traegt `Query()` in der Metadaten, der eigentliche
    # Default bleibt das einfache `None` und loest B008 nicht aus.
    upload_format: Annotated[list[str] | None, Query()] = None,
    upload_fehler: Annotated[list[str] | None, Query()] = None,
):
    repo: Repository = request.app.state.repo
    status_enum, search, since = _filters(status, q, period)
    view_enabled = request.app.state.sync.view_enabled
    # Der Schnellfilter gibt es nur mit Paperless-Anbindung; sonst ist der Wert wirkungslos.
    not_in_paperless = view_enabled and paperless == "missing"
    documents = repo.list_documents(
        status=status_enum, search=search, since=since, paperless_missing=not_in_paperless
    )
    counts = repo.status_counts()
    panel = await _list_panel_context(request, "document", doc)
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            **panel,
            "panel_enabled": True,
            "current_doc": doc,
            "documents": documents,
            "counts": counts,
            "filters": {
                "status": status or "",
                "q": q or "",
                "period": period or "",
                "paperless": "missing" if not_in_paperless else "",
            },
            "view_enabled": view_enabled,
            # Unterscheidet im Leerzustand "noch nichts da" von "Filter trifft nichts".
            "filtered": bool(status_enum or search or since or not_in_paperless),
            "upload_accept": UPLOAD_ACCEPT,
            "upload_ok": upload_ok,
            "upload_format": upload_format or [],
            "upload_fehler": upload_fehler or [],
        },
    )


@app.get("/fragment/history", response_class=HTMLResponse)
async def history_fragment(
    request: Request,
    status: str | None = Query(None),
    q: str | None = Query(None),
    period: str | None = Query(None),
    doc: int | None = Query(None),
    paperless: str | None = Query(None),
):
    repo: Repository = request.app.state.repo
    status_enum, search, since = _filters(status, q, period)
    view_enabled = request.app.state.sync.view_enabled
    not_in_paperless = view_enabled and paperless == "missing"
    documents = repo.list_documents(
        status=status_enum, search=search, since=since, paperless_missing=not_in_paperless
    )
    return templates.TemplateResponse(
        request,
        "partials/history_rows.html",
        {
            "documents": documents,
            "filtered": bool(status_enum or search or since or not_in_paperless),
            "current_doc": doc,
            "view_enabled": view_enabled,
        },
    )


def _store_upload_sync(
    source: BinaryIO, directory: Path, filename: str, partial_suffix: str
) -> Path:
    """Ruft `store_upload()` mit ihrem Keyword-only-Argument auf.

    `run_in_executor()` reicht nur Positionsargumente durch — dieser kleine Umweg über
    einen Modul-Funktionsnamen erlaubt es Tests trotzdem, `app.main.store_upload` zu
    patchen (Nachschlag über den globalen Namen erfolgt erst beim Aufruf).
    """
    return store_upload(source, directory, filename, partial_suffix=partial_suffix)


@dataclass
class UploadOutcome:
    """Ausgang der Übergabe einer einzelnen Datei (ios-app D7)."""

    filename: str
    accepted: bool
    # Nur bei Zurückweisung: unsupported_format | unusable_name | store_failed
    reason: str | None = None
    # Nur bei Annahme: Name, unter dem die Datei im Eingangsordner liegt (kollisionsfrei).
    stored_as: str | None = None


async def accept_uploads(files: list[UploadFile] | None, settings: Settings) -> list[UploadOutcome]:
    """Legt hochgeladene Dateien im Eingangsordner ab und meldet je Datei den Ausgang.

    Gemeinsamer Kern von `POST /upload` (Weboberfläche) und `POST /api/v1/upload` (App,
    ios-app D7). Ab dem Eingangsordner läuft der bestehende Watch-Folder-Weg unverändert
    weiter (PRD §Pipeline Schritt 1).

    Ein gelieferter Name durchläuft zuerst `sanitize_upload_filename()` — erst dadurch
    kann er den Eingangsordner nicht verlassen, `store_upload()` selbst prüft das nicht.
    Das Schreiben blockiert und läuft deshalb über `run_in_executor(None, …)` — dem
    Default-Executor von asyncio, keinem eigenen Thread-Pool. Genau diesen
    Default-Executor benutzt auch `Worker._scan_loop` für `scan_dir`/`_intake_file`
    (`app/worker.py`); entkoppelt ist damit nur der serielle Verarbeitungs-Pool des
    Workers von der Aufnahme, nicht die Aufnahme von dessen eigenem Executor. Auf
    Geräten mit wenigen Kernen können parallele Uploads den Default-Executor belegen
    und dadurch den Scan-Lauf verzögern.

    Die Bytes werden nur kopiert, nie verändert. Eine Nicht-Auswahl (leerer Name, leerer
    Inhalt) ergibt keinen Eintrag; eine leere Rückgabe heißt also „keine Datei“.
    """
    partial_suffix = settings.partial_suffix_list[0] if settings.partial_suffix_list else ".part"
    loop = asyncio.get_running_loop()
    outcomes: list[UploadOutcome] = []

    for file in files or []:
        if not file.filename and not file.size:
            # Klickt der Nutzer "Hochladen" ohne Auswahl, sendet der Browser trotzdem
            # einen Part mit filename="" und leerem Body (HTML-Spec) — Starlette
            # erzeugt daraus eine UploadFile. Das ist eine Nicht-Auswahl, keine
            # Formatablehnung. Ein Part mit leerem Namen, aber mit Inhalt, bleibt
            # unten eine Formatablehnung wie bisher.
            continue
        anzeige_name = file.filename or "(ohne Namen)"
        name = sanitize_upload_filename(file.filename or "")
        if not name:
            outcomes.append(UploadOutcome(anzeige_name, False, reason="unusable_name"))
            continue
        if not detection.is_supported(Path(name)):
            outcomes.append(UploadOutcome(anzeige_name, False, reason="unsupported_format"))
            continue
        try:
            target = await loop.run_in_executor(
                None, _store_upload_sync, file.file, settings.watch_dir, name, partial_suffix
            )
        except Exception:
            log.exception("Hochgeladene Datei %s konnte nicht gespeichert werden", anzeige_name)
            outcomes.append(UploadOutcome(anzeige_name, False, reason="store_failed"))
            continue
        outcomes.append(UploadOutcome(anzeige_name, True, stored_as=Path(target).name))
    return outcomes


@app.post("/upload")
async def upload(request: Request, files: Annotated[list[UploadFile] | None, File()] = None):
    """Legt hochgeladene Dateien im Eingangsordner ab (Kern: `accept_uploads`).

    Es gibt keine Session-Middleware und damit keinen Flash-Speicher — die Rückmeldung
    wandert als Query-Parameter im Redirect-Ziel mit. Deren Auswertung übernimmt die
    Dashboard-Route (Gruppe 3); hier wird das Ziel nur gebaut.

    Der Default `None` (statt einer leeren Liste als Argument-Default) vermeidet den
    veränderlichen Default-Wert (`ruff` B006).
    """
    outcomes = await accept_uploads(files, request.app.state.settings)

    ok = sum(1 for o in outcomes if o.accepted)
    # Unbrauchbarer Name und nicht unterstütztes Format zeigt die Oberfläche gemeinsam an.
    format_abgelehnt = [
        o.filename for o in outcomes if o.reason in ("unsupported_format", "unusable_name")
    ]
    fehler = [o.filename for o in outcomes if o.reason == "store_failed"]

    params: dict[str, object] = {}
    if ok:
        params["upload_ok"] = ok
    if format_abgelehnt:
        params["upload_format"] = format_abgelehnt
    if fehler:
        params["upload_fehler"] = fehler

    ziel = "/" if not params else f"/?{urlencode(params, doseq=True)}"
    return RedirectResponse(ziel, status_code=303)


def _page_limit(request: Request) -> int:
    return request.app.state.settings.max_pages_per_document


def _decision_response(result: DecisionResult, document_id: int) -> Response:
    """Übersetzt den Ausgang einer Entscheidung in eine Antwort.

    Eine wirkungslose Entscheidung (der Vorgang steht nicht mehr auf `blocked`) wird als
    Konflikt beantwortet statt still weiterzuleiten — sonst sähe ein Doppelklick aus wie
    ein zweiter Erfolg. Ein unbekannter Vorgang ist davon zu unterscheiden: Das ist kein
    Konflikt, sondern schlicht nicht vorhanden.
    """
    if result == DecisionResult.NOT_FOUND:
        return HTMLResponse("Dokument nicht gefunden", status_code=404)
    if result == DecisionResult.NOT_BLOCKED:
        return HTMLResponse(
            "Der Vorgang ist nicht (mehr) angehalten — die Entscheidung wurde nicht "
            "ausgeführt.",
            status_code=409,
        )
    if result == DecisionResult.DISCARD_FAILED:
        return HTMLResponse(
            "Das Original ließ sich nicht in den Fehlerordner verschieben. Der Vorgang "
            "bleibt angehalten und kann erneut entschieden werden; die Meldung steht im "
            "Verlauf.",
            status_code=500,
        )
    return RedirectResponse(f"/documents/{document_id}", status_code=303)


async def _original_info(request: Request, doc) -> dict:
    """Zustand des lokalen Originals für die Vorgangsansicht.

    ``state``: ``preview`` (PDF/Bild, ``<object>``), ``download`` (z. B. XML), ``gone``
    (Datei nicht mehr vorhanden, z. B. nach Ablauf der Aufbewahrung) oder ``none`` (Vorgang
    noch nicht abgeschlossen, es gibt noch nichts anzuzeigen).
    """
    if doc.status not in _ORIGINAL_STATUSES and not doc.original_path:
        return {"state": "none"}
    path = await asyncio.to_thread(
        _locate_original_sync, request.app.state.repo, request.app.state.settings, doc
    )
    if path is None:
        return {"state": "gone"}
    state = "preview" if path.suffix.lower() in _ORIGINAL_PREVIEW_TYPES else "download"
    return {"state": state, "url": f"/documents/{doc.id}/original"}


async def _document_context(
    request: Request,
    document_id: int,
    ask: bool = False,
    edit: bool = False,
    edit_view: EditView | None = None,
    frage: str | None = None,
    extra: dict | None = None,
) -> dict | None:
    """Kontext der Vorgangsansicht (Seite, Fragment, Seitenleiste); ``None`` wenn unbekannt.

    Setzt ``link_state``: ``embedded`` (verknüpft, Paperless-Ansicht geladen und in den
    Kontext gemischt), ``missing`` (in Paperless nicht mehr vorhanden — beim Öffnen erkannt
    und gespeichert, Design D4), ``unreachable`` (Paperless-Fehler, nur dieser Block) oder
    ``original`` (nicht verknüpft: lokales Original). Der Verlauf des Vorgangs heißt
    ``doc_events``, weil die Rechnungsansicht ein eigenes ``events`` mitbringt.
    """
    repo: Repository = request.app.state.repo
    doc = repo.get_document(document_id)
    if doc is None:
        return None
    sync: PaperlessSync = request.app.state.sync
    view_enabled = sync.view_enabled
    ctx: dict = {
        "doc": doc,
        "doc_events": repo.list_events(document_id),
        "page_limit": _page_limit(request),
        "retry_max": request.app.state.settings.retry_max,
        "view_enabled": view_enabled,
        "embedded": False,
        "back_doc": None,
        "link_state": "original",
    }
    if view_enabled and doc.paperless_id:
        if doc.paperless_link == PaperlessLink.MISSING:
            ctx["link_state"] = "missing"
        elif doc.paperless_link in (PaperlessLink.LINKED, PaperlessLink.LINKED_BY_NAME):
            try:
                view_ctx = await _paperless_view_context(
                    request,
                    doc.paperless_id,
                    ask=ask,
                    edit=edit,
                    edit_view=edit_view,
                    frage=frage,
                    extra=extra,
                )
            except httpx.HTTPError as exc:
                log.warning("Vorgang %s: Paperless nicht erreichbar (%s)", document_id, exc)
                ctx["link_state"] = "unreachable"
            else:
                if view_ctx is None:
                    # Paperless kennt das Dokument nicht mehr (404/403): beim Öffnen merken.
                    repo.set_paperless_link(document_id, PaperlessLink.MISSING)
                    ctx["doc"] = repo.get_document(document_id) or doc
                    ctx["link_state"] = "missing"
                else:
                    ctx.update(view_ctx)
                    ctx["embedded"] = True
                    ctx["back_doc"] = document_id
                    ctx["link_state"] = "embedded"
    if ctx["link_state"] != "embedded":
        ctx["original"] = await _original_info(request, ctx["doc"])
    return ctx


@app.get("/documents/{document_id}", response_class=HTMLResponse)
async def document_detail(
    request: Request,
    document_id: int,
    ask: str | None = Query(None),
    edit: str | None = Query(None),
    frage: str | None = Query(None),
):
    ctx = await _document_context(
        request, document_id, ask=_truthy(ask), edit=_truthy(edit), frage=frage
    )
    if ctx is None:
        return HTMLResponse("Dokument nicht gefunden", status_code=404)
    return templates.TemplateResponse(request, "detail.html", ctx)


@app.get("/fragment/documents/{document_id}", response_class=HTMLResponse)
async def document_fragment(
    request: Request,
    document_id: int,
    ask: str | None = Query(None),
    edit: str | None = Query(None),
    frage: str | None = Query(None),
):
    ctx = await _document_context(
        request, document_id, ask=_truthy(ask), edit=_truthy(edit), frage=frage
    )
    if ctx is None:
        return HTMLResponse("", status_code=404)
    return templates.TemplateResponse(request, "partials/document_panel.html", ctx)


@app.get("/documents/{document_id:int}/original")
async def document_original(request: Request, document_id: int):
    """Liefert das lokale Original eines Vorgangs aus (Design D7).

    Nur die dem Vorgang zugeordnete Datei und nur, wenn sie unter ``processed_dir`` oder
    ``error_dir`` liegt; aus ``consume`` wird nie ausgeliefert. PDF und Bilder laufen über
    dieselbe Schutzlogik wie die Paperless-Vorschau, alles andere ist ein Download.
    """
    repo: Repository = request.app.state.repo
    doc = repo.get_document(document_id)
    if doc is None:
        return Response("Dokument nicht gefunden", status_code=404)
    path = await asyncio.to_thread(
        _locate_original_sync, repo, request.app.state.settings, doc
    )
    if path is None:
        return Response("Original nicht vorhanden", status_code=404)
    suffix = path.suffix.lower()
    # Gestreamt statt gelesen (große Scans); der Typ kommt nur aus der Endungs-Whitelist.
    preview_type = _ORIGINAL_PREVIEW_TYPES.get(suffix)
    if preview_type is not None:
        return FileResponse(path, media_type=preview_type, headers=dict(_PREVIEW_HEADERS))
    return FileResponse(
        path,
        media_type=_ORIGINAL_DOWNLOAD_TYPES.get(suffix, "application/octet-stream"),
        headers={
            "Content-Disposition": _attachment_disposition(doc.original_filename),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# Beide Entscheidungen fassen das Dateisystem an (Existenzprüfung bzw. Verschieben in den
# Fehlerordner). Im Eventloop ausgeführt, würde ein geräteübergreifendes Verschieben eines
# grossen Scans — auf dem NAS liegen Eingang und Fehlerordner auf verschiedenen Volumes —
# den gesamten Dienst anhalten: Watcher, Retry-Schleife, SSE-Streams und jede weitere
# Anfrage. Deshalb in einen Thread ausgelagert.
@app.post("/documents/{document_id}/release")
async def document_release(request: Request, document_id: int):
    """Gibt einen angehaltenen Vorgang frei — er läuft trotz überschrittener Grenze."""
    result = await asyncio.to_thread(
        release_document, document_id, request.app.state.repo, request.app.state.settings
    )
    return _decision_response(result, document_id)


@app.post("/documents/{document_id}/discard")
async def document_discard(request: Request, document_id: int):
    """Verwirft einen angehaltenen Vorgang — Original in den Fehlerordner."""
    result = await asyncio.to_thread(
        discard_document, document_id, request.app.state.repo, request.app.state.settings
    )
    return _decision_response(result, document_id)


# Parameter, die eine Rückkehr zur Übersicht mit denselben Filtern/Sortierung tragen darf.
_OVERVIEW_PARAMS = ("q", "sevdesk", "ctx", "open", "dup", "review", "zahlart", "sort", "dir")


def _overview_back(back: str | None) -> str:
    """Baut aus dem Formularfeld ``back`` eine sichere Rückkehr-URL (nur bekannte Parameter,
    nur relativ auf ``/invoices`` — nie ein vom Client gelieferter Pfad)."""
    kept = [(k, v) for k, v in parse_qsl(back or "") if k in _OVERVIEW_PARAMS and v]
    return f"/invoices?{urlencode(kept)}" if kept else "/invoices"


def _invoice_title(inv, invoice_id: int) -> str:
    if inv is None:
        return f"#{invoice_id}"
    return inv.title or f"#{inv.paperless_id}"


def _overview_ctx(request: Request, params: dict) -> dict:
    """Übersichtskontext für die Weboberfläche: reicht die Dienste aus dem App-Zustand an die
    Funktion `overview_context` weiter (dieselbe nutzt die App-Schnittstelle)."""
    return overview_context(
        request.app.state.repo, request.app.state.settings, request.app.state.sync, **params
    )


def _overview_params(
    sevdesk: str | None = Query(None),
    q: str | None = Query(None),
    ctx: str | None = Query(None),
    open_: str | None = Query(None, alias="open"),
    dup: str | None = Query(None),
    review: str | None = Query(None),
    zahlart: str | None = Query(None),
    sort: str | None = Query(None),
    dir: str | None = Query(None),
    doc: int | None = Query(None),
) -> dict:
    return {
        "sevdesk": sevdesk,
        "q": q,
        "ctx": ctx,
        "open_": open_,
        "dup": dup,
        "review": review,
        "zahlart": zahlart,
        "sort": sort,
        "dir": dir,
        "doc": doc,
    }


OverviewParams = Annotated[dict, Depends(_overview_params)]


@app.get("/invoices", response_class=HTMLResponse)
async def invoices(request: Request, params: OverviewParams):
    ctx = _overview_ctx(request, params)
    if ctx["panel_enabled"]:
        ctx.update(await _list_panel_context(request, "paperless", params["doc"]))
    return templates.TemplateResponse(request, "invoices.html", ctx)


@app.get("/fragment/invoices", response_class=HTMLResponse)
async def invoices_fragment(request: Request, params: OverviewParams):
    return templates.TemplateResponse(
        request, "partials/invoice_rows.html", _overview_ctx(request, params)
    )


def _overview_status_context(request: Request) -> dict:
    """Abrufstand und Optionshinweis — ohne Filter, ändert sich mit `vouchers:sync`."""
    settings = request.app.state.settings
    sync: PaperlessSync = request.app.state.sync
    repo: Repository = request.app.state.repo
    state = repo.get_sevdesk_sync_state()
    return {
        "sevdesk_enabled": sync.sevdesk_enabled,
        "sync_state": state,
        "sync_available": state.last_success_at is not None,
        "context_label": settings.sevdesk_context_label,
        "option_missing": sync.recipient_option_available(settings.sevdesk_context_label)
        is False,
    }


# Statisch, daher VOR `/fragment/invoices/{invoice_id}` (sonst 422 wegen int-Parsing).
@app.get("/fragment/invoices/overview-status", response_class=HTMLResponse)
async def invoices_overview_status(request: Request):
    return templates.TemplateResponse(
        request, "partials/invoice_overview_status.html", _overview_status_context(request)
    )


@app.post("/invoices/sevdesk-refresh")
async def invoices_sevdesk_refresh(request: Request, back: str = Form("")):
    """Ruft die SevDesk-Belege sofort ab; ein Fehler steht danach im Abrufstand."""
    sync: PaperlessSync = request.app.state.sync
    await sync.sync_vouchers()
    return RedirectResponse(_overview_back(back), status_code=303)


@app.post("/invoices/export-batch", response_class=HTMLResponse)
async def invoices_export_batch(
    request: Request,
    ids: Annotated[list[int] | None, Form()] = None,
    back: str = Form(""),
):
    """Mehrfachexport. Das Ergebnis wird direkt als Seite gezeigt (kein Redirect): so
    braucht es keinen Zwischenspeicher, und jede Rechnung nennt ihren Grund.

    Ein erneutes Absenden ist harmlos — exportierte Rechnungen sind danach gesperrt und
    kommen als „übersprungen“ zurück (Claim gegen Doppel-Belege).
    """
    repo: Repository = request.app.state.repo
    sync: PaperlessSync = request.app.state.sync
    selected = list(dict.fromkeys(ids or []))
    back_url = _overview_back(back)
    if not selected:
        return RedirectResponse(back_url, status_code=303)
    results = await sync.export_invoices(selected)
    entries = []
    for invoice_id, outcome in results:
        inv = repo.get_invoice(invoice_id)
        entries.append(
            {
                "id": invoice_id,
                "title": _invoice_title(inv, invoice_id),
                "status": outcome.status,
                "label": EXPORT_RESULT_LABELS.get(outcome.status, str(outcome.status)),
                "reasons": outcome.reasons or ([outcome.message] if outcome.message else []),
            }
        )
    exported = sum(1 for e in entries if e["status"] == ExportStatus.EXPORTED)
    return templates.TemplateResponse(
        request,
        "invoice_batch_result.html",
        {
            "entries": entries,
            "exported": exported,
            "not_exported": len(entries) - exported,
            "back_url": back_url,
        },
    )


def _invoice_detail_context(request: Request, invoice_id: int, ask: bool = False):
    repo: Repository = request.app.state.repo
    settings = request.app.state.settings
    sync: PaperlessSync = request.app.state.sync
    inv = repo.get_invoice(invoice_id)
    if inv is None:
        return None
    option = sync.recipient_option_available(settings.sevdesk_context_label)
    overview = build_rows(
        repo,
        [inv],
        context_label=settings.sevdesk_context_label,
        threshold=settings.sevdesk_context_min_confidence,
        option_available=option,
    )
    row = overview.rows[0]
    return {
        "inv": inv,
        "row": row,
        "candidates": candidates_of(repo, row),
        "ask": ask,
        "context_label": settings.sevdesk_context_label,
        "option_missing": option is False,
        "giro_svg": _giro_svg(inv),
        "events": repo.list_invoice_events(invoice_id),
        "feature_sevdesk": settings.feature_sevdesk_export,
    }


# Alte Adresse der Rechnungsdetailseite: leitet auf die Dokumentansicht um (Design D1).
@app.get("/invoices/{invoice_id}")
async def invoice_detail(request: Request, invoice_id: int, ask: str | None = Query(None)):
    repo: Repository = request.app.state.repo
    inv = repo.get_invoice(invoice_id)
    if inv is None:
        return HTMLResponse("Rechnung nicht gefunden", status_code=404)
    target = f"/paperless/{inv.paperless_id}"
    if _truthy(ask):
        target += "?ask=1"
    return RedirectResponse(target, status_code=303)


@app.get("/fragment/invoices/{invoice_id}", response_class=HTMLResponse)
async def invoice_detail_fragment(
    request: Request, invoice_id: int, ask: str | None = Query(None)
):
    """Liefert für eine Rechnung das Fragment der Dokumentansicht — offene Tabs mit der
    alten Adresse laden damit weiter nach (SSE-Refresh)."""
    repo: Repository = request.app.state.repo
    inv = repo.get_invoice(invoice_id)
    if inv is None:
        return HTMLResponse("", status_code=404)
    ctx = await _paperless_view_context(request, inv.paperless_id, ask=_truthy(ask))
    if ctx is None:
        return HTMLResponse("", status_code=404)
    return templates.TemplateResponse(request, "partials/paperless_doc_body.html", ctx)


async def _paperless_view_context(
    request: Request,
    paperless_id: int,
    ask: bool = False,
    edit: bool = False,
    edit_view: EditView | None = None,
    frage: str | None = None,
    extra: dict | None = None,
):
    """Kontext der Dokumentansicht; ``None`` ohne Paperless-Anbindung oder bei unbekannter ID.

    Paperless-Fehler (nicht erreichbar, 5xx) laufen als Ausnahme durch und landen im
    ``httpx.HTTPError``-Handler. Der Rechnungsbereich kommt nur dazu, wenn das Feature
    aktiv ist und Lector das Dokument als Rechnung führt (Design D2).

    Bearbeiten-Modus (``edit`` oder ein fertiger ``edit_view``, z. B. nach einem Fehler beim
    Speichern): ``ctx["edit"]`` trägt das Formular. ``frage`` (``loeschen`` oder
    ``notiz-<id>``) schaltet die Rückfrage vor dem Löschen ein. ``extra`` mischt weitere
    Angaben ein (Fehlertexte der Notiz-Formulare).
    """
    sync: PaperlessSync = request.app.state.sync
    settings = request.app.state.settings
    if not sync.view_enabled:
        return None
    if edit_view is None and edit:
        edit_view = await sync.load_edit_view(paperless_id)
        if edit_view is None:
            return None
    view = edit_view.view if edit_view is not None else await sync.load_document_view(paperless_id)
    if view is None:
        return None
    public_url = (settings.paperless_public_url or settings.paperless_url).rstrip("/")
    ctx: dict = {
        "view": view,
        "ask": ask,
        "edit": edit_view,
        "document_url": f"{public_url}/documents/{paperless_id}/details" if public_url else "",
        "preview_url": f"/paperless/{paperless_id}/preview",
        "show_invoice": False,
        "recipient_enabled": sync.recipient_enabled,
        "feature_llm": sync.recipient_llm_enabled,
    }
    if edit_view is None:
        frage = (frage or "").strip()
        if frage == "loeschen":
            info = await sync.load_delete_info(paperless_id)
            if info is not None:
                ctx["delete_ask"] = {"title": info[0], "exported": info[1]}
        else:
            match = re.fullmatch(r"notiz-([0-9]{1,18})", frage)
            if match:
                note_id = int(match.group(1))
                ctx["note_ask"] = next((n for n in view.notes if n.id == note_id), None)
    if view.invoice is not None and sync.enabled:
        invoice_ctx = _invoice_detail_context(request, view.invoice.id, ask=ask)
        if invoice_ctx is not None:
            ctx.update(invoice_ctx)
            ctx["show_invoice"] = True
    if extra:
        ctx.update(extra)
    return ctx


@app.get("/paperless/{paperless_id:int}", response_class=HTMLResponse)
async def paperless_document(
    request: Request,
    paperless_id: int,
    ask: str | None = Query(None),
    edit: str | None = Query(None),
    frage: str | None = Query(None),
):
    ctx = await _paperless_view_context(
        request, paperless_id, ask=_truthy(ask), edit=_truthy(edit), frage=frage
    )
    if ctx is None:
        return HTMLResponse(
            "Dokument nicht gefunden — Paperless kennt diese ID nicht, gibt sie für Lector "
            "nicht frei oder ist nicht angebunden.",
            status_code=404,
        )
    return templates.TemplateResponse(request, "paperless_doc.html", ctx)


@app.get("/fragment/paperless/{paperless_id:int}", response_class=HTMLResponse)
async def paperless_document_fragment(
    request: Request,
    paperless_id: int,
    ask: str | None = Query(None),
    edit: str | None = Query(None),
    frage: str | None = Query(None),
):
    ctx = await _paperless_view_context(
        request, paperless_id, ask=_truthy(ask), edit=_truthy(edit), frage=frage
    )
    if ctx is None:
        return HTMLResponse("", status_code=404)
    return templates.TemplateResponse(request, "partials/paperless_doc_body.html", ctx)


# ---- Metadaten, Notizen und Löschen (Change metadaten-pflege) -----------------------


def _acting_user(request: Request) -> str | None:
    """Angemeldeter Nutzer für das Anwendungslog (OIDC-Name); ohne Anmeldung ``None``."""
    session = request.scope.get("session") or {}
    return session.get("user") or None


def _paperless_target(
    request: Request, paperless_id: int, back: str | None, query: str = ""
) -> str:
    """Ziel nach einer Schreibaktion: aus der Seitenleiste das Fragment, sonst die Seite.
    Kommt die Aktion aus der kombinierten Vorgangsansicht (``back=doc:<id>``), geht es dorthin."""
    panel = _panel_request(request)
    doc_id = _back_doc_id(back)
    if doc_id is not None:
        return f"{'/fragment/documents' if panel else '/documents'}/{doc_id}{query}"
    return f"{'/fragment/paperless' if panel else '/paperless'}/{paperless_id}{query}"


async def _paperless_form_response(
    request: Request,
    paperless_id: int,
    back: str | None,
    status: int,
    *,
    edit_view: EditView | None = None,
    extra: dict | None = None,
) -> Response:
    """Rendert Ansicht oder Bearbeiten-Formular nach einem Fehler (409/422/403).

    Der Kopf ``X-Lector-Panel: form`` sagt ``app.js``, dass der Fehlerstatus HTML für die
    Leiste trägt: Die Antwort ersetzt dann den Inhalt der Leiste statt einen Hinweis zu zeigen.
    """
    panel = _panel_request(request)
    ctx = None
    template = "partials/paperless_doc_body.html" if panel else "paperless_doc.html"
    doc_id = _back_doc_id(back)
    if doc_id is not None:
        ctx = await _document_context(
            request, doc_id, edit_view=edit_view, edit=edit_view is not None, extra=extra
        )
        if ctx is not None and ctx.get("link_state") == "embedded":
            template = "partials/document_panel.html" if panel else "detail.html"
        else:
            ctx = None
    if ctx is None:
        ctx = await _paperless_view_context(
            request, paperless_id, edit_view=edit_view, extra=extra
        )
    if ctx is None:
        return HTMLResponse("Dokument nicht gefunden", status_code=404)
    return templates.TemplateResponse(
        request, template, ctx, status_code=status, headers={"X-Lector-Panel": "form"}
    )


def _view_off(request: Request) -> Response | None:
    """404, wenn keine Paperless-Anbindung für die Ansicht besteht."""
    if request.app.state.sync.view_enabled:
        return None
    return HTMLResponse("Nicht gefunden", status_code=404)


def _int_list(values: list[str]) -> list[int]:
    """Ganze Zahlen aus Formularwerten; Unlesbares entfällt."""
    out: list[int] = []
    for raw in values:
        try:
            out.append(int(raw))
        except (TypeError, ValueError):
            continue
    return out


@app.post("/paperless/{paperless_id:int}/metadaten")
async def paperless_metadata_save(
    request: Request,
    paperless_id: int,
    title: str = Form(""),
    created: str = Form(""),
    correspondent: str = Form(""),
    document_type: str = Form(""),
    tag: Annotated[list[str] | None, Form()] = None,
    new_tags: str = Form(""),
    asn: str = Form(""),
    orig_title: str = Form(""),
    orig_created: str = Form(""),
    orig_correspondent: str = Form(""),
    orig_document_type: str = Form(""),
    orig_tag: Annotated[list[str] | None, Form()] = None,
    orig_new_tags: str = Form(""),
    orig_asn: str = Form(""),
    modified: str = Form(""),
    neu_bestaetigt: str = Form(""),
    back: str = Form(""),
):
    """Speichert die Kernfelder (Design D2). Erfolg: 303 auf die lesende Ansicht; sonst das
    Formular mit Fehlern (422), Konflikt (409) oder Hinweis auf fehlende Rechte (403)."""
    if (off := _view_off(request)) is not None:
        return off
    sync: PaperlessSync = request.app.state.sync
    form = MetadataForm(
        title=title.strip(),
        created=created.strip(),
        correspondent=correspondent.strip(),
        document_type=document_type.strip(),
        tag_ids=_int_list(tag or []),
        new_tags=new_tags.strip(),
        asn=asn.strip(),
    )
    orig = MetadataForm(
        title=orig_title.strip(),
        created=orig_created.strip(),
        correspondent=orig_correspondent.strip(),
        document_type=orig_document_type.strip(),
        tag_ids=_int_list(orig_tag or []),
        new_tags=orig_new_tags.strip(),
        asn=orig_asn.strip(),
    )
    try:
        await sync.save_metadata(
            paperless_id,
            form,
            orig,
            modified.strip() or None,
            confirm_new=_truthy(neu_bestaetigt),
            user=_acting_user(request),
        )
    except MetadataError as exc:
        edit_view = exc.edit
        if edit_view is None:
            # Ohne eigenes Formular (z. B. 403): frisch laden, die Eingaben des Nutzers bleiben.
            edit_view = await sync.load_edit_view(paperless_id)
            if edit_view is not None:
                edit_view = dataclasses.replace(edit_view, form=form)
        if edit_view is None:
            return HTMLResponse(exc.message, status_code=exc.status)
        return await _paperless_form_response(
            request,
            paperless_id,
            back,
            exc.status,
            edit_view=edit_view,
            extra={"edit_status": exc.status, "edit_message": exc.message},
        )
    return RedirectResponse(_paperless_target(request, paperless_id, back), status_code=303)


@app.post("/paperless/{paperless_id:int}/notizen")
async def paperless_note_add(
    request: Request, paperless_id: int, text: str = Form(""), back: str = Form("")
):
    if (off := _view_off(request)) is not None:
        return off
    sync: PaperlessSync = request.app.state.sync
    try:
        await sync.add_note(paperless_id, text, _acting_user(request))
    except MetadataError as exc:
        return await _paperless_form_response(
            request,
            paperless_id,
            back,
            exc.status,
            extra={"note_error": exc.message, "note_text": text},
        )
    return RedirectResponse(_paperless_target(request, paperless_id, back), status_code=303)


@app.post("/paperless/{paperless_id:int}/notizen/{note_id:int}/loeschen")
async def paperless_note_delete(
    request: Request,
    paperless_id: int,
    note_id: int,
    bestaetigt: str = Form(""),
    back: str = Form(""),
):
    """Löscht eine Notiz; ohne ``bestaetigt=1`` erst die Rückfrage (``?frage=notiz-<id>``)."""
    if (off := _view_off(request)) is not None:
        return off
    sync: PaperlessSync = request.app.state.sync
    if not _truthy(bestaetigt):
        target = _paperless_target(request, paperless_id, back, f"?frage=notiz-{note_id}")
        return RedirectResponse(target, status_code=303)
    try:
        await sync.delete_note(paperless_id, note_id, _acting_user(request))
    except MetadataError as exc:
        return await _paperless_form_response(
            request, paperless_id, back, exc.status, extra={"note_error": exc.message}
        )
    return RedirectResponse(_paperless_target(request, paperless_id, back), status_code=303)


@app.post("/paperless/{paperless_id:int}/loeschen")
async def paperless_delete(
    request: Request,
    paperless_id: int,
    bestaetigt: str = Form(""),
    back: str = Form(""),
):
    """Verschiebt das Dokument in den Paperless-Papierkorb (Design D6, D7).

    Ohne ``bestaetigt=1`` erst die Rückfrage mit Titel (``?frage=loeschen``). Nach Erfolg
    antwortet die Seitenleiste-Anfrage mit ``X-Lector-Panel: closed`` (die Leiste schließt),
    sonst geht es auf die Rückkehradresse bzw. ins Archiv.
    """
    if (off := _view_off(request)) is not None:
        return off
    sync: PaperlessSync = request.app.state.sync
    if not _truthy(bestaetigt):
        target = _paperless_target(request, paperless_id, back, "?frage=loeschen")
        return RedirectResponse(target, status_code=303)
    try:
        await sync.delete_document(paperless_id, _acting_user(request))
    except MetadataError as exc:
        return await _paperless_form_response(
            request, paperless_id, back, exc.status, extra={"delete_error": exc.message}
        )
    if _panel_request(request):
        return Response(status_code=200, headers={"X-Lector-Panel": "closed"})
    doc_id = _back_doc_id(back)
    return RedirectResponse(f"/documents/{doc_id}" if doc_id is not None else "/archiv", 303)


async def _preview_response(
    fetch: Callable[[], Awaitable[tuple[bytes, str] | None]], label: str
) -> Response:
    """Reicht eine Paperless-Dokumentvorschau über Lectors eigene Origin durch.

    So funktioniert die eingebettete Vorschau ohne Paperless-Session im Browser und
    ohne X-Frame-Options-/CORS-Probleme — die Token-Auth läuft serverseitig. Gemeinsamer
    Kern von ``/invoices/{id}/preview`` und ``/paperless/{id}/preview``; ``label`` benennt
    das Dokument im Protokoll.
    """
    try:
        result = await fetch()
    except Exception:
        log.exception("Vorschau für %s konnte nicht geladen werden", label)
        return Response("Vorschau nicht verfügbar", status_code=502)
    if result is None:
        return Response("Vorschau nicht verfügbar", status_code=404)
    content, content_type = result
    # Nur Dokumenttypen durchlassen: Ein von Paperless gelieferter text/html-Körper würde
    # sonst auf Lectors Origin ausgeführt (gespeichertes XSS über Dokumentinhalte).
    if not _PREVIEW_TYPE_RE.fullmatch(content_type.split(";", 1)[0].strip().lower()):
        log.warning("Vorschau für %s: Content-Type %r abgewiesen", label, content_type)
        return Response("Vorschau nicht verfügbar", status_code=415)
    # Eigene Frame-Header: Die Vorschau wird per <object> in die eigene Seite eingebettet, die
    # Standard-Header (frame-ancestors 'none', DENY) würden sie sperren. Die Schutz-Header-
    # Middleware setzt nur fehlende Header und lässt diese stehen.
    return Response(content, media_type=content_type, headers=dict(_PREVIEW_HEADERS))


@app.get("/invoices/{invoice_id}/preview")
async def invoice_preview(request: Request, invoice_id: int):
    """Vorschau einer bekannten Rechnung (bisherige Adresse, delegiert an den Proxy)."""
    sync: PaperlessSync = request.app.state.sync
    return await _preview_response(
        lambda: sync.fetch_preview(invoice_id), f"Rechnung {invoice_id}"
    )


@app.get("/paperless/{paperless_id:int}/preview")
async def paperless_preview(request: Request, paperless_id: int):
    """Vorschau jedes Paperless-Dokuments, das Lectors Zugang lesen darf (Design D3).

    Bewusst ohne Abgleich gegen „Lector kennt dieses Dokument“; die ID ist ein ``int``,
    damit kein Pfad in die Paperless-API eingeschleust werden kann.
    """
    sync: PaperlessSync = request.app.state.sync
    return await _preview_response(
        lambda: sync.fetch_document_preview(paperless_id), f"Dokument {paperless_id}"
    )


def _panel_request(request: Request) -> bool:
    """Kommt die Anfrage aus einem Formular der Seitenleiste (Kopf ``X-Lector-Panel: 1``)?"""
    return request.headers.get("X-Lector-Panel") == "1"


def _back_doc_id(back: str | None) -> int | None:
    """Liest das Formularfeld ``back`` (``doc:<Lector-ID>``) der kombinierten Vorgangsansicht.

    Nur eine ganze Zahl wird akzeptiert; alles andere wird ignoriert. Das Ziel entsteht
    ausschließlich aus dieser Zahl, nie aus einem vom Client gelieferten Pfad.
    """
    match = re.fullmatch(r"doc:([0-9]{1,18})", (back or "").strip())
    return int(match.group(1)) if match else None


def _invoice_redirect(
    request: Request, invoice_id: int, ask: bool = False, back: str | None = None
) -> RedirectResponse:
    """Ziel nach einer Rechnungsaktion: die Rechnungsseite, aus der Seitenleiste das
    Fragment der Dokumentansicht (Design D6). Kommt die Aktion aus der kombinierten
    Vorgangsansicht (``back=doc:<id>``), geht es zurück dorthin — als Fragment mit
    Panel-Kopf, sonst (ohne JavaScript) auf die Vorgangsseite."""
    suffix = "?ask=1" if ask else ""
    doc_id = _back_doc_id(back)
    if doc_id is not None:
        base = "/fragment/documents" if _panel_request(request) else "/documents"
        return RedirectResponse(f"{base}/{doc_id}{suffix}", status_code=303)
    if _panel_request(request):
        inv = request.app.state.repo.get_invoice(invoice_id)
        if inv is not None:
            return RedirectResponse(f"/fragment/paperless/{inv.paperless_id}{suffix}", 303)
    return RedirectResponse(f"/invoices/{invoice_id}{suffix}", status_code=303)


@app.post("/invoices/{invoice_id}/giro")
async def invoice_save_giro(
    request: Request,
    invoice_id: int,
    creditor_name: str = Form(""),
    iban: str = Form(""),
    bic: str = Form(""),
    amount: str = Form(""),
    purpose: str = Form(""),
    back: str = Form(""),
):
    sync: PaperlessSync = request.app.state.sync
    await sync.save_giro_edits(
        invoice_id,
        creditor_name=creditor_name.strip() or None,
        iban=iban.strip() or None,
        bic=bic.strip() or None,
        amount=_parse_amount(amount),
        purpose=purpose.strip() or None,
    )
    return _invoice_redirect(request, invoice_id, back=back)


@app.post("/invoices/{invoice_id}/export")
async def invoice_export(
    request: Request, invoice_id: int, confirm: str = Form(""), back: str = Form("")
):
    """Exportiert eine Rechnung. Mit Rückfragegrund und ohne ``confirm=1`` passiert nichts:
    die Detailseite zeigt dann die Rückfrage mit den Gründen (``?ask=1``). Eine harte Sperre
    steht dort ohnehin am Export-Knopf — Bestätigen ändert daran nichts."""
    sync: PaperlessSync = request.app.state.sync
    outcome = await sync.export_invoice(invoice_id, confirmed=_truthy(confirm))
    if outcome.status == ExportStatus.NEEDS_CONFIRMATION:
        return _invoice_redirect(request, invoice_id, ask=True, back=back)
    return _invoice_redirect(request, invoice_id, back=back)


@app.post("/invoices/{invoice_id}/dismiss")
async def invoice_dismiss(request: Request, invoice_id: int, back: str = Form("")):
    """Verwirft einen Prüffall; bei exportierten/laufenden/unklaren Rechnungen wirkungslos."""
    sync: PaperlessSync = request.app.state.sync
    sync.dismiss_invoice(invoice_id)
    return _invoice_redirect(request, invoice_id, back=back)


@app.post("/invoices/{invoice_id}/matches/{voucher_id}")
async def invoice_match_decision(
    request: Request,
    invoice_id: int,
    voucher_id: str,
    decision: str = Form(""),
    back: str = Form(""),
):
    """Hält fest, ob ein ähnlicher Beleg derselbe (``confirm``) oder ein anderer
    (``reject``) ist, und berechnet danach den Abgleich neu."""
    if decision not in ("confirm", "reject"):
        return HTMLResponse("Unbekannte Entscheidung", status_code=400)
    repo: Repository = request.app.state.repo
    sync: PaperlessSync = request.app.state.sync
    inv = repo.get_invoice(invoice_id)
    if inv is None:
        return HTMLResponse("Rechnung nicht gefunden", status_code=404)
    result = sync.decide_voucher_match(inv, voucher_id, decision == "confirm")
    if result == MatchDecision.NOT_OPEN:
        return HTMLResponse("Kein offener Treffer für dieses Paar", status_code=404)
    return _invoice_redirect(request, invoice_id, back=back)


@app.post("/invoices/{invoice_id}/payment-method")
async def invoice_payment_method(
    request: Request,
    invoice_id: int,
    payment_method: str = Form(""),
    due_date: str = Form(""),
    back: str = Form(""),
):
    """Korrigiert Zahlart und Fälligkeit von Hand (Herkunft „manual“, Change zahlart-erkennen).

    Schreibt zuerst nach Paperless; scheitert das, fängt der `httpx.HTTPError`-Handler es als
    Meldung ab und lokal bleibt alles beim Alten.
    """
    if payment_method not in PAYMENT_METHODS:
        return HTMLResponse("Unbekannte Zahlart", status_code=400)
    due: date | None = None
    if due_date.strip():
        try:
            due = date.fromisoformat(due_date.strip())
        except ValueError:
            return HTMLResponse("Ungültiges Fälligkeitsdatum", status_code=400)
    sync: PaperlessSync = request.app.state.sync
    try:
        found = await sync.set_payment_method(invoice_id, payment_method, due)
    except ValueError as exc:  # Feld oder Option fehlt in Paperless: Meldung, nichts gespeichert
        return HTMLResponse(f'<p class="alert">{html_escape(str(exc))}</p>', status_code=409)
    if not found:
        return HTMLResponse("Rechnung nicht gefunden", status_code=404)
    return _invoice_redirect(request, invoice_id, back=back)


@app.post("/invoices/{invoice_id}/paid")
async def invoice_paid(
    request: Request, invoice_id: int, paid: str = Form("true"), back: str = Form("")
):
    sync: PaperlessSync = request.app.state.sync
    await sync.set_paid(invoice_id, paid.lower() in ("1", "true", "on", "yes"))
    return _invoice_redirect(request, invoice_id, back=back)


def _recipient_redirect(
    page: int,
    q: str | None,
    missing: bool,
    *,
    request: Request | None = None,
    paperless_id: int | None = None,
    from_doc: bool = False,
    back: str | None = None,
) -> str:
    """Ziel nach einer Empfänger-Aktion: die Liste mit ihren Filtern, aus der Seitenleiste
    (Kopf ``X-Lector-Panel: 1``) das Fragment der Dokumentansicht (Design D6), aus der
    Dokumentseite ohne JavaScript (``view=doc``) die Dokumentseite. Aus der kombinierten
    Vorgangsansicht (``back=doc:<id>``) geht es zurück zum Vorgang."""
    doc_id = _back_doc_id(back)
    if request is not None and doc_id is not None:
        base = "/fragment/documents" if _panel_request(request) else "/documents"
        return f"{base}/{doc_id}"
    if request is not None and paperless_id is not None:
        if _panel_request(request):
            return f"/fragment/paperless/{paperless_id}"
        if from_doc:
            return f"/paperless/{paperless_id}"
    params = {"page": page}
    if q:
        params["q"] = q
    if missing:
        params["missing"] = "1"
    return f"/empfaenger?{urlencode(params)}"


def _clamp_batch_limit(raw: str, maximum: int) -> int:
    """Hält die gewünschte Menge in 1..maximum.

    Ein fehlendes oder unlesbares Feld (leeres Formularfeld — ein
    ``<input type="number">`` ohne ``required`` lässt sich leer abschicken, HTML5
    blockt das nicht) darf **niemals** den Maximallauf auslösen. Der Rückfall ist
    daher die konservative Vorbelegung (höchstens 100, nie über der Obergrenze) statt
    ``maximum`` — sonst löst ein versehentlich geleertes Feld einen Lauf über
    ``RECIPIENT_BATCH_MAX`` Dokumente aus.
    """
    fallback = min(100, maximum)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return fallback
    return max(1, min(value, maximum))


async def _batch_status_context(
    request: Request, page: int = 1, q: str | None = None, missing: bool = False
) -> dict:
    """Kontext der Batch-Toolbar.

    ``missing_total`` zählt Dokumente **ohne gesetzten Empfänger** (Paperless-Feld leer).
    Das ist bewusst nicht dieselbe Menge, die ein Lauf tatsächlich verarbeitet: Der Batch
    überspringt zusätzlich Dokumente, die bereits einen KI-Vorschlag/-Cache-Eintrag haben
    (Vorschlag unter der Konfidenzschwelle oder „unbekannt" setzt das Feld nicht). Ein
    exakter Abgleich bräuchte bei jedem Seitenaufruf einen Vollscan und ist zu teuer — die
    Anzeige benennt daher präzise, was sie zählt, statt eine 1:1-Deckung zu suggerieren.

    ``missing_total_unknown`` unterscheidet „Bestand ist 0" von „Bestand konnte nicht
    ermittelt werden" (z.B. Paperless-Aussetzer): Im Fehlerfall bleibt ``missing_total``
    zwar 0, das Template darf daraus aber **nicht** ableiten, dass nichts zu tun ist, und
    den Start-Button nicht deaktivieren — sonst bleibt der Button nach einem einzigen
    Aussetzer beim Nachladen des Fragments dauerhaft grau, bis die Seite neu geladen wird.

    ``page``/``q``/``missing`` sind die aktuellen Filter der Listenansicht. Die Formulare
    im Partial tragen sie als Hidden-Felder mit, damit der Redirect nach dem Start/Stopp
    eines Laufs auf dieselbe Seite mit denselben Filtern zurückführt statt auf Seite 1
    ohne Filter zu springen. Diese Funktion liefert den Kontext sowohl für den vollen
    Seitenaufbau als auch für die eigenständige Fragment-Route
    ``/fragment/empfaenger/batch-status`` — deshalb müssen die Werte hier und nicht nur
    in ``_recipient_context`` gesetzt werden.
    """
    sync: PaperlessSync = request.app.state.sync
    settings = sync.settings
    missing_total = 0
    missing_total_unknown = False
    # Nur ermitteln, wenn der Wert auch angezeigt wird (batch_status.html blendet den
    # Block sonst ohnehin aus) — spart den Netzwerkaufruf bei jedem Laden von /empfaenger,
    # wenn Paperless zwar verbunden, das KI-Feature aber deaktiviert ist.
    if sync.recipient_enabled and sync.recipient_llm_enabled:
        try:
            missing_total = await sync.count_missing_recipients()
        except Exception:
            log.exception("Bestand ohne Empfänger konnte nicht ermittelt werden")
            missing_total_unknown = True
    return {
        "progress": sync.batch_progress,
        "missing_total": missing_total,
        "missing_total_unknown": missing_total_unknown,
        "default_limit": min(missing_total, 100, settings.recipient_batch_max) or 1,
        "batch_max": settings.recipient_batch_max,
        "feature_llm": sync.recipient_llm_enabled,
        "recipient_enabled": sync.recipient_enabled,
        "page": page,
        "filters": {"q": q or "", "missing": missing},
        "batch_fragment_query": urlencode(
            {"page": page, "q": q or "", "missing": "1" if missing else ""}
        ),
    }


async def _recipient_context(
    request: Request,
    page: int,
    q: str | None,
    missing: bool,
    *,
    with_batch_status: bool = True,
    doc: int | None = None,
) -> dict:
    sync: PaperlessSync = request.app.state.sync
    ctx = await sync.recipient_list_context(page, q, missing, doc=doc)
    page_obj_page = ctx["page"]
    # ``partials/recipient_rows.html`` (das Zeilen-Fragment unter /fragment/empfaenger)
    # nutzt weder missing_total noch progress — der Batch-Kontext würde dort nur einen
    # ungenutzten Paperless-Zählaufruf bezahlen. Nur der volle Seitenaufbau braucht ihn.
    if with_batch_status:
        # Die tatsächlich angezeigte Seite statt des rohen page-Parameters: Falls Paperless
        # die Seite klemmt, sollen Hidden-Felder und Pager dieselbe Seite tragen.
        ctx.update(await _batch_status_context(request, page_obj_page, q, missing))
    return ctx


@app.get("/empfaenger", response_class=HTMLResponse)
async def recipients(
    request: Request,
    page: int = Query(1, ge=1),
    q: str | None = Query(None),
    missing: str | None = Query(None),
    doc: int | None = Query(None),
):
    sync: PaperlessSync = request.app.state.sync
    if not sync.recipient_enabled:
        ctx = await _batch_status_context(request, page, q or None, bool(missing))
        ctx["rows"] = []
        return templates.TemplateResponse(request, "recipients.html", ctx)
    ctx = await _recipient_context(request, page, q or None, bool(missing), doc=doc)
    ctx.update(await _list_panel_context(request, "paperless", doc))
    return templates.TemplateResponse(request, "recipients.html", ctx)


@app.get("/fragment/empfaenger", response_class=HTMLResponse)
async def recipients_fragment(
    request: Request,
    page: int = Query(1, ge=1),
    q: str | None = Query(None),
    missing: str | None = Query(None),
    doc: int | None = Query(None),
):
    sync: PaperlessSync = request.app.state.sync
    if not sync.recipient_enabled:
        return HTMLResponse("", status_code=404)
    ctx = await _recipient_context(
        request, page, q or None, bool(missing), with_batch_status=False, doc=doc
    )
    return templates.TemplateResponse(request, "partials/recipient_rows.html", ctx)


@app.get("/fragment/empfaenger/batch-status", response_class=HTMLResponse)
async def recipients_batch_status(
    request: Request,
    page: int = Query(1, ge=1),
    q: str | None = Query(None),
    missing: str | None = Query(None),
):
    ctx = await _batch_status_context(request, page, q or None, bool(missing))
    return templates.TemplateResponse(request, "partials/batch_status.html", ctx)


# Muss VOR /empfaenger/{paperless_id} stehen: Starlette matcht Routen in
# Registrierungsreihenfolge, sonst faengt die parametrisierte Route "suggest-batch"
# als paperless_id ab und die Anfrage scheitert mit 422 (int_parsing).
@app.post("/empfaenger/suggest-batch")
async def recipient_suggest_batch(
    request: Request,
    limit: str = Form(""),
    page: int = Form(1),
    q: str = Form(""),
    missing: str = Form(""),
):
    sync: PaperlessSync = request.app.state.sync
    sync.start_batch(_clamp_batch_limit(limit, sync.settings.recipient_batch_max))
    return RedirectResponse(_recipient_redirect(page, q or None, bool(missing)), status_code=303)


@app.post("/empfaenger/suggest-batch/stop")
async def recipient_suggest_batch_stop(
    request: Request,
    page: int = Form(1),
    q: str = Form(""),
    missing: str = Form(""),
):
    sync: PaperlessSync = request.app.state.sync
    sync.stop_batch()
    return RedirectResponse(_recipient_redirect(page, q or None, bool(missing)), status_code=303)


@app.post("/empfaenger/{paperless_id}")
async def recipient_set(
    request: Request,
    paperless_id: int,
    recipient: str = Form(""),
    page: int = Form(1),
    q: str = Form(""),
    missing: str = Form(""),
    view: str = Form(""),
    back: str = Form(""),
):
    sync: PaperlessSync = request.app.state.sync
    await sync.set_recipient(paperless_id, recipient.strip() or None)
    target = _recipient_redirect(
        page,
        q or None,
        bool(missing),
        request=request,
        paperless_id=paperless_id,
        from_doc=view == "doc",
        back=back,
    )
    return RedirectResponse(target, status_code=303)


@app.post("/empfaenger/{paperless_id}/suggest")
async def recipient_suggest(
    request: Request,
    paperless_id: int,
    page: int = Form(1),
    q: str = Form(""),
    missing: str = Form(""),
    view: str = Form(""),
    back: str = Form(""),
):
    sync: PaperlessSync = request.app.state.sync
    try:
        await sync.suggest_recipient(paperless_id)
    except Exception:
        log.exception("KI-Empfänger-Vorschlag für Dokument %s fehlgeschlagen", paperless_id)
    target = _recipient_redirect(
        page,
        q or None,
        bool(missing),
        request=request,
        paperless_id=paperless_id,
        from_doc=view == "doc",
        back=back,
    )
    return RedirectResponse(target, status_code=303)


# ---- Archiv: alle Paperless-Dokumente (Change dokument-archiv) ----------------------


def _int_or_none(raw: str | None) -> int | None:
    """Ganze Zahl >= 1 aus einem Adressparameter; alles andere gilt als nicht gesetzt (D3)."""
    try:
        value = int((raw or "").strip())
    except ValueError:
        return None
    return value if value >= 1 else None


def _iso_date_or_none(raw: str | None) -> str | None:
    """``YYYY-MM-DD`` aus einem Adressparameter; ein ungültiges Datum gilt als nicht gesetzt."""
    text = (raw or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    return text


async def _archive_context(
    request: Request,
    *,
    page: str | None,
    q: str | None,
    korrespondent: str | None,
    typ: str | None,
    tag: list[str],
    von: str | None,
    bis: str | None,
    sort: str | None,
    doc: str | None,
) -> dict:
    """Kontext von Archivseite und Zeilen-Fragment; ungültige Parameter werden verworfen."""
    sync: PaperlessSync = request.app.state.sync
    search = (q or "").strip() or None
    created_from = _iso_date_or_none(von)
    created_to = _iso_date_or_none(bis)
    result = await sync.list_archive(
        page=_int_or_none(page) or 1,
        query=search,
        correspondent=_int_or_none(korrespondent),
        document_type=_int_or_none(typ),
        tag_ids=[t for t in map(_int_or_none, tag) if t is not None],
        created_from=created_from,
        created_to=created_to,
        sort=sort or ARCHIVE_SORTS[0],
    )
    # Die wirksamen Filter (ohne Seite und Leiste) bilden die Adresse von Pager, Fragment und
    # Neuladen; der Standard bleibt unsichtbar, damit geteilte Links kurz sind.
    params: list[tuple[str, str]] = []
    if search:
        params.append(("q", search))
    if result.correspondent is not None:
        params.append(("korrespondent", str(result.correspondent)))
    if result.document_type is not None:
        params.append(("typ", str(result.document_type)))
    params.extend(("tag", str(t)) for t in result.tag_ids)
    if created_from:
        params.append(("von", created_from))
    if created_to:
        params.append(("bis", created_to))
    if result.sort != ARCHIVE_SORTS[0]:
        params.append(("sort", result.sort))

    def page_url(base: str, number: int) -> str:
        return f"{base}?{urlencode([*params, ('page', str(number))])}"

    return {
        "rows": result.rows,
        "count": result.count,
        "page": result.page,
        "total_pages": result.total_pages,
        "correspondents": result.correspondents,
        "document_types": result.document_types,
        "tags": result.tags,
        "filters": {
            "q": search or "",
            "korrespondent": result.correspondent,
            "typ": result.document_type,
            "tags": result.tag_ids,
            "von": created_from or "",
            "bis": created_to or "",
            "sort": result.sort,
        },
        "filtered": any(key != "sort" for key, _ in params),
        "sorts": ARCHIVE_SORT_LABELS,
        "prev_url": page_url("/archiv", result.page - 1) if result.page > 1 else None,
        "next_url": (
            page_url("/archiv", result.page + 1) if result.page < result.total_pages else None
        ),
        "fragment_url": page_url("/fragment/archiv", result.page),
        # Seitenleiste: die Liste selbst setzt die Anbindung voraus.
        "panel_enabled": True,
        "current_doc": _int_or_none(doc),
    }


@app.get("/archiv", response_class=HTMLResponse)
async def archive(
    request: Request,
    page: str | None = Query(None),
    q: str | None = Query(None),
    korrespondent: str | None = Query(None),
    typ: str | None = Query(None),
    tag: Annotated[list[str] | None, Query()] = None,
    von: str | None = Query(None),
    bis: str | None = Query(None),
    sort: str | None = Query(None),
    doc: str | None = Query(None),
):
    sync: PaperlessSync = request.app.state.sync
    if not sync.view_enabled:
        return HTMLResponse("Nicht gefunden", status_code=404)
    ctx = await _archive_context(
        request,
        page=page, q=q, korrespondent=korrespondent, typ=typ, tag=tag or [],
        von=von, bis=bis, sort=sort, doc=doc,
    )  # fmt: skip
    ctx.update(await _list_panel_context(request, "paperless", ctx["current_doc"]))
    return templates.TemplateResponse(request, "archive.html", ctx)


@app.get("/fragment/archiv", response_class=HTMLResponse)
async def archive_fragment(
    request: Request,
    page: str | None = Query(None),
    q: str | None = Query(None),
    korrespondent: str | None = Query(None),
    typ: str | None = Query(None),
    tag: Annotated[list[str] | None, Query()] = None,
    von: str | None = Query(None),
    bis: str | None = Query(None),
    sort: str | None = Query(None),
    doc: str | None = Query(None),
):
    sync: PaperlessSync = request.app.state.sync
    if not sync.view_enabled:
        return HTMLResponse("", status_code=404)
    ctx = await _archive_context(
        request,
        page=page, q=q, korrespondent=korrespondent, typ=typ, tag=tag or [],
        von=von, bis=bis, sort=sort, doc=doc,
    )  # fmt: skip
    return templates.TemplateResponse(request, "partials/archive_rows.html", ctx)


# ---- Stammdaten zusammenführen (Changes korrespondenten- und stammdaten-zusammenfuehren) ----

MERGE_ROOT = "/archiv/stammdaten"
MERGE_VERDICT_LABELS = {
    "gleich": "Wahrscheinlich dieselbe Organisation",
    "unsicher": "Unsicher",
    "verschieden": "Wahrscheinlich verschieden",
    None: "Nur Namensvergleich",
}

def _verdict_label(kind: MasterKind, verdict: str | None) -> str:
    """Anzeigetext des KI-Urteils; „Organisation“ passt nur zu Korrespondenten."""
    if verdict == "gleich" and kind.key != "correspondent":
        return "Wahrscheinlich dasselbe"
    return MERGE_VERDICT_LABELS.get(verdict, MERGE_VERDICT_LABELS[None])


# HTTP-Status je Fehlerart, wenn eine Aktion die Seite mit Fehlermeldung neu zeigt.
_MERGE_ERROR_STATUS = {
    "rechte": 403,
    "paperless": 502,
    "nicht_gefunden": 409,
    "konflikt": 409,
    "geschuetzt": 409,
}
_MERGE_AI_NOTES = {
    "aus": (
        "Die KI-Bewertung ist nicht eingeschaltet; "
        "die Gruppen stammen nur aus dem Namensvergleich."
    ),
    "ok": (
        "Die KI hat die Gruppen bewertet. Sie ändert nichts; "
        "zusammengeführt wird nur nach Ihrer Bestätigung."
    ),
}
_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
_LINEBREAKS_RE = re.compile(r"\s*[\r\n]+\s*")


def _one_line(value: object) -> str:
    """Name einzeilig darstellen: Zeilenumbrüche (z. B. Begründungstext eines Werkzeugs am Tag)
    werden zu einem sichtbaren ⏎. Das Escapen übernimmt Jinja."""
    return _LINEBREAKS_RE.sub(" ⏎ ", str(value if value is not None else "")).strip()


def _safe_color(value: object) -> str | None:
    """Farbe eines Tags nur, wenn sie genau #rrggbb ist; sonst entfällt sie (kein freier Text
    im style-Attribut)."""
    return value if isinstance(value, str) and _COLOR_RE.fullmatch(value) else None


templates.env.filters["one_line"] = _one_line
templates.env.filters["safe_color"] = _safe_color


def _without(ids: list[int], target_id: int) -> list[int]:
    """Der bleibende Eintrag darf in der Auswahl angehakt sein; er fällt nicht weg."""
    return [i for i in ids if i != target_id]


def _merge_service(request: Request) -> MasterdataMergeService:
    return request.app.state.correspondent_merge


def _merge_base(kind: MasterKind) -> str:
    return f"{MERGE_ROOT}/{kind.slug}"


def _merge_gate(request: Request, art: str) -> tuple[MasterKind | None, Response | None]:
    """Art aus dem Pfad; 404 ohne Archiv und bei unbekannter Art."""
    if (off := _view_off(request)) is not None:
        return None, off
    kind = KINDS_BY_SLUG.get(art)
    if kind is None:
        return None, HTMLResponse("Nicht gefunden", status_code=404)
    return kind, None


_MERGE_PARTIAL = "Das Teilergebnis steht im Protokoll und lässt sich rückgängig machen."


def _merge_error_text(exc: MergeError, kind: MasterKind) -> str:
    if exc.kind == "rechte" and exc.message != superuser_message(kind):
        text = (
            "In Paperless fehlt die Berechtigung für diese Änderung. Das Konto von Lector braucht "
            f"Rechte zum Ändern von Dokumenten sowie zum Anlegen und Löschen von {kind.plural}."
        )
    else:
        text = exc.message
    text = _one_line(text)
    return f"{text} {_MERGE_PARTIAL}" if exc.merge_id else text


def _doc_ids_text(ids: list[int], limit: int = 20) -> str:
    shown = ", ".join(f"#{i}" for i in ids[:limit])
    return shown + (f" und {len(ids) - limit} weitere" if len(ids) > limit else "")


def _merge_notice(
    request: Request, kind: MasterKind, ergebnis: str | None, merge_id: str | None
) -> str | None:
    """Ergebnismeldung nach einer Aktion (PRG); nur feste Codes, kein freier Text aus der URL."""
    service = _merge_service(request)
    record = service.repo.get_correspondent_merge(_int_or_none(merge_id) or 0)
    if record is not None and record.kind != kind.key:
        record = None
    if ergebnis == "suche":
        return "Die Suche ist abgeschlossen."
    if ergebnis == "abgelehnt":
        return "Die Gruppe wird nicht mehr vorgeschlagen. Unten lässt sich das zurücknehmen."
    if ergebnis == "zurueckgenommen":
        return "Die Markierung ist zurückgenommen. Die Gruppe erscheint wieder."
    if ergebnis == "zusammengefuehrt" and record is not None:
        names = ", ".join(f"„{_one_line(s['name'])}“" for s in record.sources)
        count = sum(len(v) for v in record.moved.values())
        return (
            f"Zusammengeführt: {names} in „{_one_line(record.target_name)}“ "
            f"({count} {'Dokument' if count == 1 else 'Dokumente'} umgehängt)."
        )
    if ergebnis == "rueckgaengig" and record is not None and record.undo_result:
        res = record.undo_result
        restored = len(res.get("restored", []))
        back = res.get("documents_back", 0)
        text = (
            f"Rückgängig gemacht: {restored} {'Eintrag' if restored == 1 else 'Einträge'} "
            f"wiederhergestellt, {back} {'Dokument' if back == 1 else 'Dokumente'} zurückgehängt."
        )
        parts = [_one_line(n) for n in res.get("notes", [])]
        if res.get("not_removed"):
            parts.append(f"Nicht abgenommen bei: {_doc_ids_text(res['not_removed'])}.")
        return " ".join([text, *parts]).strip()
    return None


def _entry_extras(kind: MasterKind, item: dict, items: dict[int, dict]) -> dict:
    """Angaben je Eintrag für die Anzeige; bei Tags Farbe, Ober-Tag-Name und Posteingang."""
    if kind.key != "tag":
        return {}
    parent = item.get("parent")
    parent_name = items.get(parent, {}).get("name") if isinstance(parent, int) else None
    return {
        "color": _safe_color(item.get("color")),
        "parent": _one_line(parent_name) if parent_name else None,
        "inbox": bool(item.get("is_inbox_tag", False)),
    }


def _merge_groups(
    run, by_id: dict, kind: MasterKind, service: MasterdataMergeService, items: dict[int, dict]
) -> list[dict]:
    """Gruppen der letzten Suche für die Anzeige, sortiert (gleich, unsicher, ohne Urteil,
    verschieden) mit frischen Namen und Zahlen. Einträge, die es nicht mehr gibt, entfallen.

    Vorbelegung: "bleibt" ist der KI-Vorschlag, sonst der Eintrag mit den meisten Dokumenten;
    ein von Lector verwendeter Eintrag (geschützt) geht beidem vor, weil er nicht wegfallen darf.
    Vorausgewählt (zum Zusammenführen) sind alle Einträge nur bei Urteil „gleich“, geschützte nie;
    sonst keiner, damit nichts ohne eigene Entscheidung in die Rückfrage geht.
    """
    groups: list[dict] = []
    for g in sort_groups(run.groups, by_id):
        ids = [i for i in g.ids if i in by_id]
        if len(ids) < 2:
            continue
        reasons = {i: service.protection_reason(kind, by_id[i].name) for i in ids}
        protected = [i for i in ids if reasons[i]]
        keep = g.keep_id
        if keep not in ids:
            keep = max(ids, key=lambda i: (by_id[i].document_count, -i))
        if protected and keep not in protected:
            keep = max(protected, key=lambda i: (by_id[i].document_count, -i))
        groups.append(
            {
                "ids": ids,
                "key": ",".join(map(str, ids)),
                "verdict": g.verdict,
                "verdict_label": _verdict_label(kind, g.verdict),
                "confidence": round(g.confidence * 100) if g.confidence is not None else None,
                "reason": g.reason,
                "source": g.source,
                "keep": keep,
                "documents": sum(by_id[i].document_count for i in ids),
                "entries": [
                    {
                        "id": i,
                        "name": by_id[i].name,
                        "count": by_id[i].document_count,
                        "checked": g.verdict == "gleich" and not reasons[i],
                        "protected": reasons[i],
                        **_entry_extras(kind, items.get(i, {}), items),
                    }
                    for i in ids
                ],
            }
        )
    return groups


async def _merge_context(
    request: Request, kind: MasterKind, *, notice: str | None = None, error: str | None = None
) -> dict:
    service = _merge_service(request)
    run = service.last_run(kind=kind)
    groups: list[dict] = []
    load_error = None
    lector_entries: list[dict] = []
    if run is not None:
        try:
            items = await service.items(kind)
            by_id = {
                i: CorrEntry(i, str(it.get("name") or ""), int(it.get("document_count") or 0))
                for i, it in items.items()
            }
            # Veraltete IDs aus der gespeicherten Suche zählen bei „kein Duplikat“ nicht mit.
            run = service.last_run(set(by_id), kind=kind) or run
            groups = _merge_groups(run, by_id, kind, service, items)
            lector_entries = [
                {"name": e.name, "reason": reason}
                for e in by_id.values()
                if (reason := service.protection_reason(kind, e.name))
            ]
        except MergeError as exc:
            load_error = _merge_error_text(exc, kind)
    return {
        "kind": kind,
        "run": run,
        "ai_note": _MERGE_AI_NOTES.get(run.ai_status or "") if run else None,
        "groups": groups,
        "lector_entries": lector_entries,
        "load_error": load_error,
        "merges": await service.merges_overview(kind=kind),
        "rejections": service.rejections(kind=kind),
        "notice": notice,
        "error": error,
        "merge_base": _merge_base(kind),
        "tabs": [
            {"label": k.plural, "href": _merge_base(k), "active": k.key == kind.key}
            for k in KINDS.values()
        ],
    }


async def _merge_page(
    request: Request,
    kind: MasterKind,
    *,
    notice: str | None = None,
    error: str | None = None,
    status: int = 200,
) -> Response:
    ctx = await _merge_context(request, kind, notice=notice, error=error)
    return templates.TemplateResponse(request, "masterdata_merge.html", ctx, status_code=status)


async def _merge_failed(request: Request, kind: MasterKind, exc: MergeError) -> Response:
    return await _merge_page(
        request,
        kind,
        error=_merge_error_text(exc, kind),
        status=_MERGE_ERROR_STATUS.get(exc.kind, 502),
    )


def _legacy_merge_redirect(request: Request, suffix: str = "") -> Response:
    """Alte Adresse unter /archiv/korrespondenten: 301 auf die neue, Query bleibt erhalten."""
    target = f"{_merge_base(CORRESPONDENT)}{suffix}"
    if request.url.query:
        target += f"?{request.url.query}"
    return RedirectResponse(target, status_code=301)


@app.get("/archiv/korrespondenten")
async def correspondents_merge_legacy(request: Request):
    if (off := _view_off(request)) is not None:
        return off
    return _legacy_merge_redirect(request)


@app.get("/archiv/korrespondenten/zusammenfuehren")
async def correspondents_merge_confirm_legacy(request: Request):
    if (off := _view_off(request)) is not None:
        return off
    return _legacy_merge_redirect(request, "/zusammenfuehren")


@app.get(MERGE_ROOT)
async def masterdata_merge_root(request: Request):
    if (off := _view_off(request)) is not None:
        return off
    return RedirectResponse(_merge_base(CORRESPONDENT), status_code=307)


@app.get(MERGE_ROOT + "/{art}", response_class=HTMLResponse)
async def masterdata_merge(
    request: Request,
    art: str,
    ergebnis: str | None = Query(None),
    id: str | None = Query(None),
):
    kind, off = _merge_gate(request, art)
    if off is not None:
        return off
    return await _merge_page(request, kind, notice=_merge_notice(request, kind, ergebnis, id))


@app.post(MERGE_ROOT + "/{art}/suchen")
async def masterdata_merge_search(request: Request, art: str):
    kind, off = _merge_gate(request, art)
    if off is not None:
        return off
    try:
        await _merge_service(request).search(_acting_user(request), kind=kind)
    except MergeError as exc:
        return await _merge_failed(request, kind, exc)
    return RedirectResponse(f"{_merge_base(kind)}?ergebnis=suche", status_code=303)


@app.get(MERGE_ROOT + "/{art}/zusammenfuehren", response_class=HTMLResponse)
async def masterdata_merge_confirm(
    request: Request,
    art: str,
    target: str | None = Query(None),
    source: Annotated[list[str] | None, Query()] = None,
):
    """Rückfrage mit frischen Zahlen und den Zuordnungsregeln der wegfallenden Einträge."""
    kind, off = _merge_gate(request, art)
    if off is not None:
        return off
    target_id = _int_or_none(target) or 0
    try:
        preview = await _merge_service(request).preview(
            target_id, _without(_int_list(source or []), target_id), kind=kind
        )
    except MergeError as exc:
        return await _merge_failed(request, kind, exc)
    return templates.TemplateResponse(
        request,
        "masterdata_merge_confirm.html",
        {
            "kind": kind,
            "preview": preview,
            "merge_base": _merge_base(kind),
            "superuser_message": superuser_message(kind),
        },
    )


@app.post(MERGE_ROOT + "/{art}/zusammenfuehren")
async def masterdata_merge_run(
    request: Request,
    art: str,
    target: str = Form(""),
    source: Annotated[list[str] | None, Form()] = None,
    bestaetigt: str = Form(""),
):
    """Führt zusammen. Ohne bestaetigt=1 geht es zurück zur Rückfrage, nichts ändert sich."""
    kind, off = _merge_gate(request, art)
    if off is not None:
        return off
    target_id = _int_or_none(target) or 0
    sources = _without(_int_list(source or []), target_id)
    if not _truthy(bestaetigt):
        query = urlencode([("target", str(target_id)), *(("source", str(s)) for s in sources)])
        return RedirectResponse(f"{_merge_base(kind)}/zusammenfuehren?{query}", status_code=303)
    try:
        record = await _merge_service(request).merge(
            target_id, sources, _acting_user(request), kind=kind
        )
    except MergeError as exc:
        return await _merge_failed(request, kind, exc)
    return RedirectResponse(
        f"{_merge_base(kind)}?ergebnis=zusammengefuehrt&id={record.id}", status_code=303
    )


@app.post(MERGE_ROOT + "/{art}/ablehnen")
async def masterdata_merge_reject(
    request: Request, art: str, gruppe: Annotated[list[str] | None, Form()] = None
):
    """Markiert eine Gruppe als „kein Duplikat“ (Namen kommen frisch aus Paperless)."""
    kind, off = _merge_gate(request, art)
    if off is not None:
        return off
    ids = sorted(set(_int_list(gruppe or [])))
    if len(ids) < 2:
        return HTMLResponse("Eine Gruppe hat mindestens zwei Einträge", status_code=422)
    service = _merge_service(request)
    try:
        by_id = await service.entries(kind)
    except MergeError:
        by_id = {}
    names = [by_id[i].name if i in by_id else f"#{i}" for i in ids]
    service.reject(ids, names, _acting_user(request), kind=kind)
    return RedirectResponse(f"{_merge_base(kind)}?ergebnis=abgelehnt", status_code=303)


@app.post(MERGE_ROOT + "/{art}/ablehnungen/{key}/zuruecknehmen")
async def masterdata_merge_unreject(request: Request, art: str, key: str):
    kind, off = _merge_gate(request, art)
    if off is not None:
        return off
    if not _merge_service(request).unreject(key, kind=kind):
        return HTMLResponse("Nicht gefunden", status_code=404)
    return RedirectResponse(f"{_merge_base(kind)}?ergebnis=zurueckgenommen", status_code=303)


@app.post(MERGE_ROOT + "/{art}/protokoll/{merge_id:int}/rueckgaengig")
async def masterdata_merge_undo(request: Request, art: str, merge_id: int):
    kind, off = _merge_gate(request, art)
    if off is not None:
        return off
    service = _merge_service(request)
    record = service.repo.get_correspondent_merge(merge_id)
    if record is not None and record.kind != kind.key:
        # Ein Protokolleintrag wird nur unter seiner eigenen Art rückgängig gemacht.
        return HTMLResponse("Nicht gefunden", status_code=404)
    try:
        await service.undo(merge_id, _acting_user(request))
    except MergeError as exc:
        return await _merge_failed(request, kind, exc)
    return RedirectResponse(
        f"{_merge_base(kind)}?ergebnis=rueckgaengig&id={merge_id}", status_code=303
    )


@app.get("/events")
async def sse(request: Request):
    bus: EventBus = request.app.state.bus
    queue = bus.subscribe()

    async def stream():
        try:
            # Initiales Kommentar-Event hält die Verbindung offen.
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    document_id = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {document_id}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(stream(), media_type="text/event-stream")
