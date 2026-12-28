"""Orchestrierung des entkoppelten GiroCode-/SevDesk-Features.

``PaperlessSync`` ist der einzige Ort, der Paperless- und SevDesk-Client zusammenführt:

- ``sync_once`` wird periodisch vom Worker aufgerufen: liest Rechnungen (anhand des
  Paperless-Dokumententyps), ermittelt fehlende GiroCode-Zahldaten und merkt mit dem SevDesk-
  Tag versehene Dokumente zum Export vor (bzw. exportiert automatisch).
- ``export_invoice`` / ``set_paid`` / ``save_giro_edits`` sind die UI-Aktionen.

Alle Schreibvorgänge nach Paperless (Custom Fields, Tags, Notiz) laufen über
``_write_back_*``-Helfer, damit der Rückschrieb an einer Stelle gebündelt ist.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from dataclasses import field as dc_field
from datetime import UTC, date, datetime
from enum import StrEnum
from urllib.parse import urlencode

import httpx

from .config import Settings
from .context_classification import same_label
from .detection import extract_embedded_invoice_xml
from .girocode import (
    PaymentData,
    extract_from_einvoice_xml,
    extract_from_ocr_text,
    valid_iban,
)
from .models import (
    ArchivePage,
    ArchiveRow,
    GiroStatus,
    InvoiceEventType,
    MatchKind,
    PaperlessInvoice,
    RecipientCache,
    RecipientRow,
    RecipientStatus,
    RecipientSuggestion,
    SevdeskStatus,
    SevdeskVoucher,
)
from .paperless import (
    CF_TYPE_BOOLEAN,
    CF_TYPE_DATE,
    CF_TYPE_STRING,
    DocumentPage,
    NoteEntry,
    PaperlessClient,
    PaperlessDocument,
    PaperlessFieldError,
    SelectField,
)
from .recipient_llm import RecipientSuggester
from .repository import _UNSET, InvoiceUpsert, Repository, UpsertResult, _Unset
from .sevdesk import SevdeskClient, _as_iso_date
from .sevdesk_export_checks import (
    ExportBlockers,
    ExportOutcome,
    ExportStatus,
    export_blockers,
)
from .sevdesk_matching import compute_matches
from .zahlart import (
    DETECTOR_VERSION,
    PAYMENT_LABELS,
    PAYMENT_METHODS,
    PaymentMethodResult,
    detect,
)

log = logging.getLogger("lector.paperless_sync")

# „Alle Rechnungen“ für die Neuberechnung des Abgleichs (list_invoices ist sonst auf 200 begrenzt).
_ALL_INVOICES = 1_000_000

# Seitengröße der Empfänger-Übersicht.
RECIPIENT_PAGE_SIZE = 50

# Archiv: Seitengröße und die erlaubten Sortierungen (Design D2/D3); die erste ist der Standard.
ARCHIVE_PAGE_SIZE = 50
ARCHIVE_SORTS = ("-created", "created", "-added", "title")

# Nach so vielen Fehlschlägen in Folge wird der Lauf beendet: ein dauerhaft gedrosseltes
# oder fehlkonfiguriertes Konto soll nicht wirkungslos durch hunderte Dokumente laufen.
BATCH_ERROR_STREAK = 10
# Der Lauf meldet Fortschritt höchstens so oft — sonst erzeugt ein Lauf über 1500
# Dokumente ebenso viele SSE-Ereignisse für jeden verbundenen Client.
BATCH_PUBLISH_INTERVAL = 2.0


# Lebensdauer der Namenslisten (Korrespondenten, Dokumenttypen, Tags, Felder), siehe Design D4.
NAME_CACHE_TTL = 600.0

# So lange gilt eine nach dem Neuladen weiter unbekannte ID als „fehlt“ und löst kein
# weiteres Neuladen aus (gelöscht oder für Lectors Zugang nicht sichtbar).
NAME_MISS_TTL = 60.0

# Art der Namensliste -> Methode des Paperless-Clients, die ``{id: name}`` liefert.
_NAME_LOADERS = {
    "correspondent": "correspondent_map",
    "document_type": "document_type_map",
    "tag": "tag_map",
    "field": "custom_field_map",
}


@dataclass
class CustomFieldValue:
    """Ein Custom Field eines Dokuments mit Namen und lesbarem Wert (nur Anzeige)."""

    name: str
    value: str


@dataclass
class DocumentView:
    """Alles, was die Dokumentansicht zu einem Paperless-Dokument anzeigt."""

    paperless_id: int
    title: str
    correspondent: str | None
    document_type: str | None
    created: datetime | None
    added: datetime | None
    archive_serial_number: int | None
    page_count: int | None
    tags: list[str]
    custom_fields: list[CustomFieldValue]
    notes: list[NoteEntry]
    # Lector-Rechnung zu diesem Dokument (nur bei bekannter Rechnung), sonst ``None``.
    invoice: PaperlessInvoice | None
    # Empfänger-Feld: existiert es, welche Optionen gibt es, welcher Wert ist gesetzt.
    recipient_field_present: bool
    recipient_options: list[str]
    current_recipient: str | None


@dataclass
class MetadataForm:
    """Die bearbeitbaren Kernfelder eines Dokuments, so wie das Formular sie trägt."""

    title: str = ""
    # "YYYY-MM-DD" oder leer.
    created: str = ""
    # Namen (nicht IDs); leer = keiner.
    correspondent: str = ""
    document_type: str = ""
    tag_ids: list[int] = dc_field(default_factory=list)
    # Neue Tags, durch Komma getrennt.
    new_tags: str = ""
    # Archivnummer als Text; leer = keine.
    asn: str = ""


@dataclass
class EditView:
    """Alles, was das Bearbeiten-Formular braucht (Design D1-D4)."""

    view: DocumentView
    # Eingaben des Nutzers (bei Fehlern bleiben sie stehen) und Stand beim Öffnen.
    form: MetadataForm
    orig: MetadataForm
    modified: str | None
    correspondents: list[str]
    document_types: list[str]
    tags: list[tuple[int, str]]
    # Feld -> Meldung (title, created, correspondent, document_type, tags, asn, __all__).
    errors: dict[str, str] = dc_field(default_factory=dict)
    # Feld -> aktueller Paperless-Wert als Anzeige (nur bei Konflikt).
    conflict: dict[str, str] = dc_field(default_factory=dict)
    # Anzeige der neu anzulegenden Namen, z. B. "Korrespondent: X", "Tag: Y".
    new_names: list[str] = dc_field(default_factory=list)
    needs_confirm_new: bool = False


class MetadataError(Exception):
    """Speichern oder Schreiben in Paperless nicht möglich.

    ``status``: 409 Konflikt, 422 Eingabe/Bestätigung/Feldfehler, 403 Token darf nicht.
    ``edit`` trägt das Formular für die erneute Anzeige, falls es eines gibt.
    """

    def __init__(self, status: int, message: str, edit: EditView | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.edit = edit


# Paperless-Feldname (400-Antwort) -> Feld des Formulars.
_PAPERLESS_FIELD_MAP = {
    "title": "title",
    "created": "created",
    "correspondent": "correspondent",
    "document_type": "document_type",
    "tags": "tags",
    "archive_serial_number": "asn",
    "non_field_errors": "__all__",
    "__all__": "__all__",
}

_FORBIDDEN_MESSAGE = "Lectors Paperless-Zugang darf das nicht."


def _norm_name(name: str) -> str:
    return name.strip().casefold()


def _split_names(text: str) -> list[str]:
    """Zerlegt kommagetrennte Namen; leere und (ohne Groß-/Kleinschreibung) doppelte entfallen."""
    seen: set[str] = set()
    out: list[str] = []
    for part in text.split(","):
        name = part.strip()
        if name and _norm_name(name) not in seen:
            seen.add(_norm_name(name))
            out.append(name)
    return out


def _find_id(names: dict[int, str], name: str) -> int | None:
    wanted = _norm_name(name)
    for i, n in names.items():
        if _norm_name(n) == wanted:
            return i
    return None


def _select_options_of(definitions: list[dict]) -> dict[int, dict[str, str]]:
    """Liest die Optionen aller select-Felder: ``{field_id: {wert: label}}``.

    Paperless 2.x liefert ``extra_data.select_options`` als Liste von ``{id, label}`` (der
    Wert am Dokument ist die Options-ID), ältere Versionen als Liste von Texten (der Wert ist
    der Index).
    """
    result: dict[int, dict[str, str]] = {}
    for f in definitions:
        if f.get("data_type") != "select" or f.get("id") is None:
            continue
        options: dict[str, str] = {}
        for index, opt in enumerate((f.get("extra_data") or {}).get("select_options") or []):
            if isinstance(opt, dict):
                if opt.get("id") is not None and opt.get("label"):
                    options[str(opt["id"])] = str(opt["label"])
            else:
                options[str(index)] = str(opt)
        result[int(f["id"])] = options
    return result


def _format_field_value(value: object) -> str:
    """Lesbare Darstellung eines Custom-Field-Werts; leer wird zu „—“."""
    if value is None or value == "" or value == []:
        return "—"
    if isinstance(value, bool):
        return "Ja" if value else "Nein"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or "—"
    return str(value)


def _write_back_error(exc: Exception) -> str:
    """Gekürzte Fehlermeldung für das Ereignis „Rückschrieb fehlgeschlagen“."""
    return f"{type(exc).__name__}: {exc}"[:200]


def _recipient_cache_complete(cache: RecipientCache | None) -> bool:
    """Ein Cache-Eintrag gilt als vollständig, wenn ein Vorschlag (Status != ``none``) UND
    eine IT-Consulting-Einschätzung vorliegen. Alte Einträge aus der Zeit vor der
    Export-Übersicht haben keinen Wert und werden vom Batch-Lauf nachgeholt. Ein
    Vorschlag „unbekannt“ mit gültigem Wert ist vollständig."""
    return (
        cache is not None
        and cache.status != RecipientStatus.NONE
        and cache.it_probability is not None
    )


def _iso_date_or_none(value: object) -> str | None:
    """ISO-Datum (JJJJ-MM-TT) aus einem Custom-Field-Wert; alles andere ergibt None."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


def _parse_paperless_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class MatchDecision(StrEnum):
    """Ergebnis von `PaperlessSync.decide_voucher_match`."""

    DECIDED = "decided"  # Entscheidung gespeichert
    ALREADY = "already"  # dieselbe Entscheidung stand schon (Doppelklick)
    NOT_OPEN = "not_open"  # kein offener ähnlicher Treffer für dieses Paar


@dataclass
class BatchProgress:
    """Zustand des KI-Batch-Laufs. Lebt nur im Prozess — ein Neustart verwirft ihn."""

    running: bool = False
    total: int = 0
    done: int = 0
    failed: int = 0
    # Dokumente, die zwischen Einplanung und Verarbeitung anderweitig einen Empfänger
    # oder Vorschlag bekommen haben (manuell oder Einzelvorschlag) — zählen bewusst
    # weder als "done" noch als "failed", sollen aber sichtbar sein statt den
    # Fortschrittsbalken einfach stehen zu lassen.
    skipped: int = 0
    remaining: int = 0
    stopped: bool = False
    aborted_reason: str | None = None
    finished_at: datetime | None = None


@dataclass
class _StepStats:
    """Zähler eines Sync-Schritts für die Laufzeit-Logzeile (nur Zahlen, keine Titel)."""

    checked: int = 0
    new: int = 0
    changed: int = 0


def _unique_docs(docs: list[PaperlessDocument]) -> list[PaperlessDocument]:
    """Entfernt doppelte Dokumente (erstes Vorkommen gilt).

    Paginiert Paperless nach ``-created`` und kommt während des Abrufs ein Dokument hinzu,
    verschieben sich die Seiten und ein Dokument erscheint zweimal. Ohne Bereinigung liefen
    Ereignis und Zahldaten-Auslese doppelt.
    """
    seen: set[int] = set()
    unique: list[PaperlessDocument] = []
    for doc in docs:
        if doc.id not in seen:
            seen.add(doc.id)
            unique.append(doc)
    return unique


class PaperlessSync:
    def __init__(self, settings: Settings, repo: Repository) -> None:
        self.settings = settings
        self.repo = repo
        self._ids: dict[str, int | None] | None = None
        # Zahlart-Auswahlfeld samt Zuordnung Schlüssel <-> Options-ID (Change zahlart-erkennen);
        # wird mit den IDs in _resolve gefüllt. None = Feld nicht auflösbar.
        self._payment_field: SelectField | None = None
        self._payment_option_by_key: dict[str, str] = {}
        self._payment_key_by_option: dict[str, str] = {}
        # Im laufenden Sync geladene Dokumente (für den Nachlauf der Zahlart, ohne Extra-Abruf).
        self._run_docs: dict[int, PaperlessDocument] = {}
        # True, wenn das Auflösen der Zahlart-Felder mit einem Fehler scheiterte (nicht: Feld
        # fehlt ohne Auto-Anlage). Dann wird nichts erkannt und gespeichert.
        self._payment_error = False
        # Rechnungen, deren Erkennung oder Rückschrieb im Prozess scheiterte: sie kommen im
        # Nachlauf ans Ende der Portion. Rechnungen, deren E-Rechnung nicht lesbar war, werden
        # nicht erneut heruntergeladen.
        self._payment_failed: set[int] = set()
        self._einvoice_failed: set[int] = set()
        self._lock = asyncio.Lock()
        # Empfänger-Feature: aufgelöstes select-Feld + Korrespondenten-Map (lazy gecacht).
        self._recipient_field: SelectField | None = None
        self._recipient_field_resolved = False
        # Namenslisten je Art: ``{art: (Ladezeitpunkt, {id: name})}``, siehe ``_names``.
        self._name_cache: dict[str, tuple[float, dict[int, str]]] = {}
        # Negativ-Cache: ``{(art, id): Zeitpunkt}`` für IDs, die nach einem Neuladen fehlten.
        self._name_misses: dict[tuple[str, int], float] = {}
        # Select-Optionen je Custom Field (``{field_id: {wert: label}}``), zusammen mit der
        # Feldnamen-Liste geladen und von ihr verwaltet.
        self._field_options: dict[int, dict[str, str]] = {}
        self._progress = BatchProgress()
        self._batch_stop = False
        # Referenz auf den laufenden Batch-Task halten, damit der Event-Loop ihn nicht
        # (er hält nur schwache Referenzen) mitten im Lauf garbage-collected.
        self._batch_task: asyncio.Task[int] | None = None
        # Serialisiert das Zurückschreiben des Empfängers (manuell vs. KI-Batch), damit
        # ein nebenläufiger Batch-Write keinen gerade manuell gesetzten Empfänger überschreibt.
        self._recipient_write_lock = asyncio.Lock()
        # Verhindert überlappende Belegabrufe (Worker-Takt vs. Knopf in der Übersicht).
        self._voucher_lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        s = self.settings
        return bool(s.feature_paperless_sync and s.paperless_url and s.paperless_token)

    @property
    def view_enabled(self) -> bool:
        """Dokumentansicht und Vorschau-Proxy brauchen nur URL + Token (wie die Empfänger)."""
        s = self.settings
        return bool(s.paperless_url and s.paperless_token)

    @property
    def sevdesk_enabled(self) -> bool:
        s = self.settings
        return bool(s.feature_sevdesk_export and s.sevdesk_api_token)

    @property
    def recipient_enabled(self) -> bool:
        """Empfänger-Verwaltung benötigt nur die Paperless-Anbindung (unabhängig vom Sync)."""
        s = self.settings
        return bool(s.paperless_url and s.paperless_token)

    @property
    def recipient_llm_enabled(self) -> bool:
        s = self.settings
        return bool(self.recipient_enabled and s.feature_recipient_llm and s.anthropic_api_key)

    @property
    def batch_progress(self) -> BatchProgress:
        return self._progress

    def stop_batch(self) -> None:
        """Bittet den laufenden Batch, nach dem aktuellen Dokument zu enden."""
        if self._progress.running:
            self._batch_stop = True

    async def shutdown(self) -> None:
        """Bricht einen laufenden Batch beim Herunterfahren des Prozesses ab und wartet ihn ab.

        Ohne diesen Schritt könnte der Task bei einem SIGTERM mitten im Lauf auf eine
        bereits geschlossene Repository-Verbindung zugreifen, weil das Lifespan-``finally``
        sonst sofort mit ``repo.close()`` fortfährt, während der Task noch läuft.
        """
        task = self._batch_task
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _paperless(self) -> PaperlessClient:
        return PaperlessClient(self.settings.paperless_url, self.settings.paperless_token)

    def _sevdesk(self) -> SevdeskClient:
        return SevdeskClient(self.settings.sevdesk_base_url, self.settings.sevdesk_api_token)

    def _suggester(self) -> RecipientSuggester:
        # Mit Label fordert der Aufruf zusätzlich die IT-Consulting-Wahrscheinlichkeit an;
        # das Label steht beim Start fest, damit das Prompt-Caching erhalten bleibt.
        return RecipientSuggester(
            self.settings.anthropic_api_key,
            self.settings.recipient_llm_model,
            context_label=self.settings.sevdesk_context_label,
        )

    # ---- ID-Auflösung (Doctype, Tags, Custom Fields) ---------------------

    async def _resolve(self, client: PaperlessClient) -> dict[str, int | None]:
        if self._ids is not None:
            return self._ids
        s = self.settings
        ids: dict[str, int | None] = {}
        ids["doctype"] = await client.resolve_document_type_id(s.paperless_invoice_doctype)
        ids["sevdesk_tag"] = await self._tag_id(client, s.sevdesk_tag, create=True)
        ids["tag_sevdesk_done"] = await self._tag_id(client, s.tag_sevdesk_done, create=True)
        ids["tag_paid"] = await self._tag_id(client, s.tag_paid, create=True)
        ids["cf_giro_iban"] = await self._field_id(client, s.cf_giro_iban, CF_TYPE_STRING)
        ids["cf_giro_amount"] = await self._field_id(client, s.cf_giro_amount, CF_TYPE_STRING)
        ids["cf_sevdesk_id"] = await self._field_id(client, s.cf_sevdesk_id, CF_TYPE_STRING)
        ids["cf_exported_at"] = await self._field_id(client, s.cf_exported_at, CF_TYPE_DATE)
        ids["cf_paid"] = await self._field_id(client, s.cf_paid, CF_TYPE_BOOLEAN)
        await self._resolve_payment_fields(client, ids)
        # Nur gecacht, wenn das Zahlart-Feld aufgelöst ist. Sonst (Fehler oder Feld fehlt) wird
        # im nächsten Lauf erneut aufgelöst; so greift ein später angelegtes Feld ohne Neustart.
        if self._payment_field is not None:
            self._ids = ids
        return ids

    async def _resolve_payment_fields(
        self, client: PaperlessClient, ids: dict[str, int | None]
    ) -> None:
        """Löst Zahlart (select) und Fälligkeit (date) auf; Fehler dabei stoppen den Sync nicht.

        Fehlende Optionen ergänzt Lector nur bei PAPERLESS_AUTO_CREATE_FIELDS. Lässt sich ein
        Feld nicht auflösen, bleibt es None: Es wird nichts nach Paperless geschrieben, die
        Erkennung speichert aber trotzdem lokal.
        """
        s = self.settings
        self._payment_field = None
        self._payment_error = False
        self._payment_option_by_key = {}
        self._payment_key_by_option = {}
        ids["cf_payment_method"] = None
        ids["cf_due_date"] = None
        try:
            field = await client.ensure_select_field(
                s.cf_payment_method,
                list(PAYMENT_LABELS.values()),
                create=s.paperless_auto_create_fields,
            )
            if field is not None:
                by_label = {label.casefold(): opt for label, opt in field.label_to_id.items()}
                for key, label in PAYMENT_LABELS.items():
                    option = by_label.get(label.casefold())
                    if option is not None:
                        self._payment_option_by_key[key] = option
                        self._payment_key_by_option[option] = key
                    else:
                        log.warning(
                            "Option '%s' fehlt im Feld '%s' (Auto-Anlage deaktiviert)",
                            label,
                            s.cf_payment_method,
                        )
                self._payment_field = field
                ids["cf_payment_method"] = field.field_id
        except httpx.TransportError:
            raise
        except Exception as exc:
            self._payment_error = True
            log.warning("Zahlart-Feld '%s' nicht auflösbar: %s", s.cf_payment_method, exc)
        try:
            ids["cf_due_date"] = await self._field_id(client, s.cf_due_date, CF_TYPE_DATE)
        except httpx.TransportError:
            raise
        except Exception as exc:
            self._payment_error = True
            log.warning("Fälligkeits-Feld '%s' nicht auflösbar: %s", s.cf_due_date, exc)

    async def _field_id(self, client: PaperlessClient, name: str, dtype: str) -> int | None:
        if self.settings.paperless_auto_create_fields:
            return await client.ensure_custom_field(name, dtype)
        for field in await client.list_custom_fields():
            if field.get("name", "").lower() == name.lower():
                return int(field["id"])
        log.warning("Custom Field '%s' fehlt in Paperless (Auto-Anlage deaktiviert)", name)
        return None

    async def _tag_id(self, client: PaperlessClient, name: str, *, create: bool) -> int | None:
        for tag in await client.list_tags():
            if tag.get("name", "").lower() == name.lower():
                return int(tag["id"])
        if create and self.settings.paperless_auto_create_fields:
            return await client.ensure_tag(name)
        return None

    # ---- periodischer Sync ----------------------------------------------

    async def sync_once(self) -> None:
        if not self.enabled:
            return
        async with self._lock:
            stats: dict[str, _StepStats] = {}
            seconds: dict[str, float] = {}
            try:
                async with self._paperless() as client:
                    ids = await self._resolve(client)
                    # Korrespondenten-Karte EINMAL je Lauf holen statt je Dokument einzeln
                    # abzufragen (vormals ein HTTP-Aufruf pro Dokument — bei geteilten
                    # Korrespondenten mehrere hundert Anfragen je Lauf). Bewusst NICHT
                    # prozessweit gecacht wie ``_corr_map_cached``: ein in Paperless
                    # umbenannter Korrespondent soll sofort im nächsten Lauf stimmen,
                    # nicht erst nach einem Neustart.
                    corr_map = await client.correspondent_map()
                    # Empfänger-Feld ebenfalls einmal je Lauf auflösen (Optionen-ID ->
                    # Label); fehlt es, bleibt recipient_label lokal unangetastet.
                    recipient_field = await client.resolve_select_field(
                        self.settings.cf_recipient
                    )
                    if recipient_field is not None:
                        self._recipient_field = recipient_field
                        self._recipient_field_resolved = True
                    started = time.monotonic()
                    stats["invoices"] = await self._sync_invoices(
                        client, ids, corr_map, recipient_field
                    )
                    seconds["invoices"] = time.monotonic() - started
                    started = time.monotonic()
                    await self._backfill_payment_methods(client, ids, self._run_docs)
                    seconds["payment"] = time.monotonic() - started
                    started = time.monotonic()
                    stats["tag"] = await self._sync_sevdesk_tag(
                        client, ids, corr_map, recipient_field
                    )
                    seconds["tag"] = time.monotonic() - started
                    started = time.monotonic()
                    await self._retry_write_backs(client, ids)
                    seconds["write_backs"] = time.monotonic() - started
            except httpx.ConnectError as exc:
                # Paperless (noch) nicht erreichbar — typisch beim Start, wenn der
                # webserver-Container später hochfährt. Nächster Lauf greift erneut.
                log.warning("Paperless nicht erreichbar, überspringe Sync: %s", exc)
            except Exception:
                log.exception("Paperless-Sync fehlgeschlagen")
        # Gespiegelte Felder (Empfänger, Beleg-Vermerk) und Rechnungen haben sich ggf.
        # geändert: Treffer neu berechnen — ohne SevDesk-Aufruf, auf Basis des Abzugs.
        started = time.monotonic()
        try:
            self.recompute_matches()
        except Exception:
            log.exception("Neuberechnung des Belegabgleichs nach dem Sync fehlgeschlagen")
        seconds["recompute"] = time.monotonic() - started
        if stats:
            self._log_run(stats, seconds)

    @staticmethod
    def _log_run(stats: dict[str, _StepStats], seconds: dict[str, float]) -> None:
        """Eine INFO-Zeile je Lauf: Zahlen und Dauer je Schritt (keine Titel/Namen)."""
        inv = stats.get("invoices", _StepStats())
        tag = stats.get("tag", _StepStats())
        log.info(
            "Paperless-Sync: Rechnungen geprüft=%s neu=%s geändert=%s (%.2f s); "
            "SevDesk-Tag geprüft=%s neu=%s geändert=%s (%.2f s); "
            "Rückschriebe %.2f s; Belegabgleich %.2f s",
            inv.checked,
            inv.new,
            inv.changed,
            seconds.get("invoices", 0.0),
            tag.checked,
            tag.new,
            tag.changed,
            seconds.get("tag", 0.0),
            seconds.get("write_backs", 0.0),
            seconds.get("recompute", 0.0),
        )

    @staticmethod
    def _count(stats: _StepStats, outcomes) -> None:
        for outcome in outcomes.values():
            stats.checked += 1
            if outcome.result is UpsertResult.NEW:
                stats.new += 1
            elif outcome.result is UpsertResult.CHANGED:
                stats.changed += 1

    def _mirrored_fields(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        doc: PaperlessDocument,
        recipient_field: SelectField | None,
    ) -> dict[str, str | None]:
        """Paperless-Felder, die lokal gespiegelt werden (Design 2), als ``upsert_invoice``-kwargs.

        Nur Felder, die in Paperless auflösbar sind, kommen vor: Fehlt das Empfänger-Feld
        oder das Feld „SevDesk-Beleg“, fehlt der kwarg und die lokale Spalte bleibt, wie sie
        ist (kein NULL aus Unkenntnis). Ist das Feld vorhanden, aber am Dokument leer oder
        entfernt, ergibt das ``None`` und damit lokal NULL.
        """
        mirrored: dict[str, str | None] = {}
        if recipient_field is not None:
            option_id = client.select_value(doc, recipient_field.field_id)
            mirrored["recipient_label"] = (
                recipient_field.id_to_label.get(option_id) if option_id else None
            )
        voucher_field_id = ids.get("cf_sevdesk_id")
        if voucher_field_id is not None:
            value: str | None = None
            for cf in doc.custom_fields:
                if int(cf.get("field")) == voucher_field_id:
                    raw = cf.get("value")
                    value = str(raw).strip() if raw is not None else None
                    break
            mirrored["paperless_voucher_ref"] = value or None
        # Zahlart und Fälligkeit: nur ein auflösbarer, gesetzter Wert aus Paperless gilt; ein
        # leeres Feld lässt die lokale Angabe stehen (die Erkennung füllt es, siehe D7).
        if self._payment_field is not None:
            option_id = client.select_value(doc, self._payment_field.field_id)
            if option_id:
                key = self._payment_key_by_option.get(option_id)
                if key is not None:
                    mirrored["payment_method"] = key
                else:
                    log.warning(
                        "Zahlart-Option %s an Dokument %s nicht auflösbar, lokal unverändert",
                        option_id,
                        doc.id,
                    )
        # Fälligkeit: Steht die Zahlart in Paperless, gilt auch ein leeres "Fällig am" (lokal
        # leeren). Ohne Zahlart in Paperless zählt nur ein gesetztes Datum.
        if ids.get("cf_due_date") is not None:
            due = self._due_of(doc, ids)
            if due is not None or "payment_method" in mirrored:
                mirrored["due_date"] = due
        return mirrored

    @staticmethod
    def _due_of(doc: PaperlessDocument, ids: dict[str, int | None]) -> str | None:
        """ISO-Datum aus dem Feld "Fällig am" des Dokuments, sonst None."""
        due_field_id = ids.get("cf_due_date")
        if due_field_id is None:
            return None
        for cf in doc.custom_fields:
            if int(cf.get("field")) == due_field_id:
                return _iso_date_or_none(cf.get("value"))
        return None

    async def _sync_invoices(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        corr_map: dict[int, str],
        recipient_field: SelectField | None = None,
    ) -> _StepStats:
        stats = _StepStats()
        self._run_docs = {}
        doctype_id = ids.get("doctype")
        if doctype_id is None:
            log.warning(
                "Dokumententyp '%s' in Paperless nicht gefunden",
                self.settings.paperless_invoice_doctype,
            )
            return stats
        # Phase 1: Angaben sammeln (Korrespondentenname ggf. per await, kein DB-Schreiben).
        docs = _unique_docs(await client.list_documents(document_type_id=doctype_id))
        self._run_docs = {doc.id: doc for doc in docs}
        rows = [
            await self._upsert_row(client, ids, doc, corr_map, recipient_field) for doc in docs
        ]
        # Phase 2: alle Änderungen in einer Transaktion; unveränderte Rechnungen bleiben
        # unberührt (kein Schreiben, kein Live-Signal).
        outcomes = self.repo.upsert_invoices(rows)
        self._count(stats, outcomes)
        # Phase 3: Folgeschritte je Rechnung. Das SYNCED-Ereignis entsteht nur bei echter
        # Änderung (Neuanlage/geänderter Titel/Korrespondent) — sonst würde invoice_events
        # bei jedem Idle-Sync unbegrenzt wachsen.
        for doc, row in zip(docs, rows, strict=True):
            outcome = outcomes[doc.id]
            before = outcome.before
            # ``_UNSET`` (Name nicht auflösbar) zählt nicht als Korrespondentenwechsel.
            corr_changed = (
                not isinstance(row.correspondent, _Unset)
                and before is not None
                and before.correspondent != row.correspondent
            )
            if before is None or before.title != doc.title or corr_changed:
                self.repo.add_invoice_event(outcome.invoice_id, InvoiceEventType.SYNCED)
            if before is None or before.giro_status == GiroStatus.NONE:
                await self._extract_and_store(client, ids, outcome.invoice_id, doc, corr_map)
            # Neue Rechnung ohne Zahlart in Paperless: erkennen und zurückschreiben. Der
            # Altbestand ohne Zahlart läuft in Portionen über _backfill_payment_methods.
            if before is None and not self._paperless_has_payment(client, doc):
                await self._detect_and_store_payment(client, ids, outcome.invoice_id, doc)
        return stats

    # ---- Zahlart und Fälligkeit (Change zahlart-erkennen) -----------------

    def _paperless_has_payment(self, client: PaperlessClient, doc: PaperlessDocument) -> bool:
        """True, wenn am Dokument in Paperless schon eine Zahlart steht (auflösbar oder nicht)."""
        if self._payment_field is None:
            return False
        return bool(client.select_value(doc, self._payment_field.field_id))

    async def _einvoice_xml(
        self, client: PaperlessClient, doc: PaperlessDocument, inv: PaperlessInvoice
    ) -> bytes | None:
        """XML der E-Rechnung, falls das Dokument eine ist; sonst None (kein Abruf).

        Ein gescheiterter Abruf wird je Rechnung und Prozess nicht wiederholt.
        """
        name = (doc.original_file_name or "").lower()
        if inv.source != "einvoice" and not name.endswith(".xml"):
            return None
        if inv.id in self._einvoice_failed:
            return None
        try:
            content, filename = await client.download_original(doc.id)
            if filename.lower().endswith(".xml"):
                return content
            return extract_embedded_invoice_xml(content)
        except httpx.TransportError:
            raise
        except Exception:
            self._einvoice_failed.add(inv.id)
            log.exception("E-Rechnung zu Dokument %s nicht lesbar, nur Textlauf", doc.id)
            return None

    async def _push_payment(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        inv: PaperlessInvoice,
        doc: PaperlessDocument,
        method: str,
        due: date | None,
        source: str,
        hint: str | None,
        *,
        store: bool,
    ) -> bool:
        """Schreibt eine erkannte Zahlart nach Paperless, aber nur in ein noch leeres Feld.

        Das Dokument wird dafür frisch geladen: Steht dort inzwischen eine Zahlart, wird sie
        lokal übernommen (Herkunft "paperless") und nichts geschrieben. Mit store=True
        speichert die Methode das Ergebnis lokal; mit store=False (Nachtrag) steht es lokal
        schon. Rückgabe False: nichts erledigt, die Rechnung bleibt für einen späteren Lauf.
        """
        pf = self._payment_field
        option = self._payment_option_by_key.get(method)
        if pf is not None and option is not None:
            fresh = await client.get_document(doc.id)
            current = client.select_value(fresh, pf.field_id)
            if current:
                key = self._payment_key_by_option.get(current)
                if key is None:
                    log.warning(
                        "Zahlart-Option %s an Dokument %s nicht auflösbar, nichts geschrieben",
                        current,
                        doc.id,
                    )
                    return False
                if not store and key == method:
                    # Nachtrag eines lokalen Werts: Steht dort schon genau dieser Wert (etwa
                    # von Lector im selben Lauf geschrieben, die Dokumentliste war veraltet),
                    # bleibt Herkunft und Regelstand lokal unverändert.
                    return True
                fresh_due = self._due_of(fresh, ids)
                self.repo.set_payment_info(
                    inv.id,
                    key,
                    date.fromisoformat(fresh_due) if fresh_due else None,
                    "paperless",
                    None,
                )
                return True
            values: dict[int, object] = {pf.field_id: option}
            due_field_id = ids.get("cf_due_date")
            if due is not None and due_field_id is not None:
                values[due_field_id] = due.isoformat()
            await client.set_custom_fields(doc.id, values)
        elif pf is not None:
            log.warning(
                "Zahlart '%s' hat in Paperless keine Option, nichts geschrieben", method
            )
            return False
        if store:
            # Von Lector erkannte Werte tragen den Regelstand, damit sie nach einem Regel-Update
            # genau einmal neu bewertet werden.
            version = DETECTOR_VERSION if source in ("text", "einvoice") else None
            self.repo.set_payment_info(
                inv.id, method, due, source, hint, detector_version=version
            )
        return True

    async def _detect_payment(
        self, client: PaperlessClient, doc: PaperlessDocument, inv: PaperlessInvoice
    ) -> PaymentMethodResult:
        """Führt die Erkennung für ein Dokument aus (bei E-Rechnungen mit dem XML)."""
        xml = await self._einvoice_xml(client, doc, inv)
        created = _parse_paperless_date(doc.created)
        return detect(
            doc.content or "",
            einvoice_xml=xml,
            document_date=created.date() if created else None,
        )

    async def _detect_and_store_payment(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        invoice_id: int,
        doc: PaperlessDocument,
        inv: PaperlessInvoice | None = None,
    ) -> bool:
        """Erkennt Zahlart und Fälligkeit, schreibt sie nach Paperless und speichert sie lokal.

        Schlägt das Schreiben fehl oder ist das Zahlart-Feld wegen eines Fehlers nicht
        auflösbar, bleibt die lokale Zahlart leer; der Nachlauf versucht es später erneut.
        Fehlt das Feld ohne Auto-Anlage, wird nur lokal gespeichert (der Nachtrag schreibt
        später). Eine vorhandene (auch manuelle) Zahlart wird nie überschrieben.
        """
        if self._payment_error:
            return False
        inv = inv or self.repo.get_invoice(invoice_id)
        if inv is None or inv.payment_method is not None:
            return False
        try:
            result = await self._detect_payment(client, doc, inv)
            ok = await self._push_payment(
                client, ids, inv, doc, result.method, result.due_date, result.source,
                result.hint, store=True,
            )
        except httpx.TransportError:
            raise
        except Exception:
            log.exception("Zahlart für Dokument %s fehlgeschlagen", doc.id)
            ok = False
        if ok:
            self._payment_failed.discard(inv.id)
        else:
            self._payment_failed.add(inv.id)
        return ok

    async def _backfill_payment_methods(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        docs: dict[int, PaperlessDocument],
    ) -> int:
        """Erkennt die Zahlart für bis zu PAYMENT_BACKFILL_BATCH Rechnungen ohne Zahlart.

        Der Text kommt aus der im Lauf geladenen Dokumentenliste (kein Extra-Abruf). Dokumente,
        an denen in Paperless schon eine Zahlart steht, bleiben außen vor. Gescheiterte
        Rechnungen kommen ans Ende der Portion, damit sie den Nachlauf nicht blockieren.
        Danach trägt der Nachtrag lokal erkannte Werte nach, die in Paperless noch fehlen.
        """
        if self._payment_error:
            return 0
        batch = self.settings.payment_backfill_batch
        eligible = {
            doc_id for doc_id, doc in docs.items() if not self._paperless_has_payment(client, doc)
        }
        todo = self.repo.invoices_without_payment_method(
            batch, paperless_ids=eligible, prefer_last=self._payment_failed
        )
        done = 0
        for inv in todo:
            doc = docs[inv.paperless_id]
            if await self._detect_and_store_payment(client, ids, inv.id, doc, inv):
                done += 1
        if todo:
            log.info("Zahlart nachgetragen: %s von %s Rechnungen", done, len(todo))
        if self._payment_field is not None:
            await self._push_local_payments(client, ids, docs, eligible, batch)
        await self._redetect_payments(client, ids, docs, batch)
        return done

    async def _redetect_payments(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        docs: dict[int, PaperlessDocument],
        batch: int,
    ) -> int:
        """Bewertet von Lector erkannte Zahlarten mit älterem Regelstand einmal neu.

        Gleiche Portion und gleiche Dokumente wie der Nachlauf. Manuelle und aus Paperless
        übernommene Werte bleiben außen vor. Gescheiterte Rechnungen kommen ans Ende.
        Rückgabe: Zahl der geänderten Rechnungen.
        """
        todo = self.repo.invoices_needing_redetection(
            batch,
            paperless_ids=set(docs),
            prefer_last=self._payment_failed,
            version=DETECTOR_VERSION,
        )
        checked = 0
        changed = 0
        for inv in todo:
            try:
                outcome = await self._redetect_one(client, ids, docs[inv.paperless_id], inv)
            except httpx.TransportError:
                raise
            except Exception:
                log.exception(
                    "Neubewertung der Zahlart für Dokument %s gescheitert", inv.paperless_id
                )
                outcome = None
            if outcome is None:
                self._payment_failed.add(inv.id)
                continue
            self._payment_failed.discard(inv.id)
            checked += 1
            if outcome:
                changed += 1
        if todo:
            log.info(
                "Zahlart neu bewertet: %s von %s Rechnungen, %s geändert",
                checked,
                len(todo),
                changed,
            )
        return changed

    async def _redetect_one(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        doc: PaperlessDocument,
        inv: PaperlessInvoice,
    ) -> bool | None:
        """Neubewertung einer Rechnung. True: geändert, False: unverändert, None: gescheitert.

        Ein abweichendes Ergebnis geht nur nach Paperless, wenn dort noch der von Lector
        geschriebene Wert steht (oder das Feld leer ist). Hat inzwischen jemand etwas anderes
        gesetzt, gilt der Paperless-Wert (Herkunft "paperless"); damit endet die Neubewertung.
        """
        result = await self._detect_payment(client, doc, inv)
        if inv.payment_source == "einvoice" and result.source != "einvoice":
            # E-Rechnung nicht lesbar (XML fehlt oder Abruf gescheitert): die Textvermutung
            # darf den Wert aus der E-Rechnung nicht ersetzen; später erneut versuchen.
            log.warning(
                "Neubewertung für Dokument %s ohne E-Rechnung-XML übersprungen", doc.id
            )
            return None
        if result.method == inv.payment_method and result.due_date == inv.due_date:
            self.repo.set_payment_info(
                inv.id, result.method, result.due_date, result.source, result.hint,
                detector_version=DETECTOR_VERSION,
            )
            return False
        pf = self._payment_field
        if pf is not None:
            option = self._payment_option_by_key.get(result.method)
            if option is None:
                log.warning(
                    "Zahlart '%s' hat in Paperless keine Option, nichts geschrieben", result.method
                )
                return None
            fresh = await client.get_document(doc.id)
            current = client.select_value(fresh, pf.field_id)
            local_option = self._payment_option_by_key.get(inv.payment_method or "")
            if current and current != local_option:
                key = self._payment_key_by_option.get(current)
                if key is None:
                    log.warning(
                        "Zahlart-Option %s an Dokument %s nicht auflösbar, nichts geschrieben",
                        current,
                        doc.id,
                    )
                    self.repo.update_invoice(
                        inv.id, payment_detector_version=DETECTOR_VERSION
                    )
                    return False
                fresh_due = self._due_of(fresh, ids)
                self.repo.set_payment_info(
                    inv.id,
                    key,
                    date.fromisoformat(fresh_due) if fresh_due else None,
                    "paperless",
                    None,
                    detector_version=None,
                )
                return False
            values: dict[int, object] = {pf.field_id: option}
            due_field_id = ids.get("cf_due_date")
            if due_field_id is not None:
                fresh_due = self._due_of(fresh, ids)
                local_due = inv.due_date.isoformat() if inv.due_date else None
                # Eine von Hand gesetzte Fälligkeit bleibt; nur leere oder von Lector
                # geschriebene Werte werden ersetzt bzw. geleert.
                if fresh_due in (None, local_due):
                    if result.due_date is not None:
                        values[due_field_id] = result.due_date.isoformat()
                    elif fresh_due is not None:
                        values[due_field_id] = None
            await client.set_custom_fields(doc.id, values)
        self.repo.set_payment_info(
            inv.id, result.method, result.due_date, result.source, result.hint,
            detector_version=DETECTOR_VERSION,
        )
        return True

    async def _push_local_payments(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        docs: dict[int, PaperlessDocument],
        eligible: set[int],
        batch: int,
    ) -> int:
        """Schreibt lokal erkannte Zahlarten nach Paperless, wo das Feld dort noch leer ist.

        Fall: Das Feld fehlte beim Erkennen (Auto-Anlage aus) und wurde später angelegt.
        Gleiche Portion wie der Nachlauf, nur Dokumente des Laufs.
        """
        todo = self.repo.invoices_with_unpushed_payment(
            batch, paperless_ids=eligible, prefer_last=self._payment_failed
        )
        done = 0
        for inv in todo:
            try:
                ok = await self._push_payment(
                    client, ids, inv, docs[inv.paperless_id], inv.payment_method,
                    inv.due_date, inv.payment_source or "text", inv.payment_hint, store=False,
                )
            except httpx.TransportError:
                raise
            except Exception:
                log.exception("Nachtrag der Zahlart für Dokument %s gescheitert", inv.paperless_id)
                ok = False
            if ok:
                self._payment_failed.discard(inv.id)
                done += 1
            else:
                self._payment_failed.add(inv.id)
        return done

    async def set_payment_method(
        self, invoice_id: int, method: str, due_date: date | None
    ) -> bool:
        """Korrektur von Hand: schreibt Zahlart und Fälligkeit nach Paperless und lokal.

        Herkunft ist danach "manual", der Hinweis bleibt unverändert. Scheitert das Schreiben
        nach Paperless, wird die Ausnahme weitergereicht und lokal nichts geändert (sonst
        überschriebe der nächste Sync die Korrektur mit dem alten Paperless-Wert). Ist das
        Feld oder die Option in Paperless nicht vorhanden, gibt es einen ValueError mit
        verständlicher Meldung, ebenfalls ohne lokale Änderung.
        Rückgabe False bei unbekannter Rechnung; ungültige Zahlart wirft ValueError.
        """
        if method not in PAYMENT_METHODS:
            raise ValueError(f"Unbekannte Zahlart: {method!r}")
        inv = self.repo.get_invoice(invoice_id)
        if inv is None:
            return False
        if self.enabled:
            name = self.settings.cf_payment_method
            async with self._paperless() as client:
                ids = await self._resolve(client)
                if self._payment_field is None:
                    raise ValueError(f"Das Paperless-Feld ‚{name}‘ ist nicht auflösbar")
                option = self._payment_option_by_key.get(method)
                if option is None:
                    raise ValueError(
                        f"Option ‚{PAYMENT_LABELS[method]}‘ fehlt im Paperless-Feld ‚{name}‘"
                    )
                values: dict[int, object] = {self._payment_field.field_id: option}
                if ids.get("cf_due_date") is not None:
                    values[ids["cf_due_date"]] = due_date.isoformat() if due_date else None
                await client.set_custom_fields(inv.paperless_id, values)
        self.repo.set_payment_info(invoice_id, method, due_date, "manual")
        return True

    async def _upsert_row(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        doc: PaperlessDocument,
        corr_map: dict[int, str],
        recipient_field: SelectField | None,
    ) -> InvoiceUpsert:
        return InvoiceUpsert(
            paperless_id=doc.id,
            title=doc.title,
            correspondent=await self._correspondent_for_sync(client, doc, corr_map),
            document_date=doc.created,
            **self._mirrored_fields(client, ids, doc, recipient_field),
        )

    async def _sync_sevdesk_tag(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        corr_map: dict[int, str],
        recipient_field: SelectField | None = None,
    ) -> _StepStats:
        stats = _StepStats()
        tag_id = ids.get("sevdesk_tag")
        if tag_id is None:
            return stats
        # Zweiphasig wie ``_sync_invoices``: sammeln, einmal gesammelt schreiben, dann je
        # Rechnung vormerken/exportieren.
        docs = _unique_docs(await client.list_documents(tag_ids=[tag_id]))
        rows = [
            await self._upsert_row(client, ids, doc, corr_map, recipient_field) for doc in docs
        ]
        outcomes = self.repo.upsert_invoices(rows)
        self._count(stats, outcomes)
        for doc in docs:
            invoice_id = outcomes[doc.id].invoice_id
            inv = self.repo.get_invoice(invoice_id)
            if not inv:
                continue
            auto_export = self.sevdesk_enabled and self.settings.sevdesk_auto_export
            # Aus `none` wird vorgemerkt. Eine bereits `queued`e Rechnung wird nur bei
            # Auto-Export erneut bewertet (sie wartete ggf. auf den ersten Belegabruf).
            # `review` (Nutzer entscheidet, auch wenn die Gründe inzwischen weggefallen
            # sind) und `dismissed` bleiben, wie sie sind.
            was_queued = inv.sevdesk_status == SevdeskStatus.QUEUED
            if inv.sevdesk_status != SevdeskStatus.NONE and not (was_queued and auto_export):
                continue
            # Auto-Export nur mit Abgleich: ohne je erfolgreichen Belegabruf fehlt der Abzug,
            # gegen den Dubletten erkannt werden — dann nur vormerken (wie ohne Auto-Export).
            sync_available = self.repo.get_sevdesk_sync_state().last_success_at is not None
            if was_queued and not sync_available:
                continue
            blockers = self._blockers_for(inv)
            if blockers.hard:
                # Schon in SevDesk: weder vormerken noch exportieren. Der Status bleibt;
                # das Ereignis entsteht nur beim ersten Erkennen bzw. wenn sich der
                # Grund ändert, damit nicht jeder Sync-Lauf eines schreibt.
                prefix = "nicht exportiert" if was_queued else "nicht vorgemerkt"
                self._add_event_once(
                    invoice_id,
                    InvoiceEventType.SEVDESK_REVIEW,
                    f"{prefix}: {blockers.hard}",
                )
                continue
            if blockers.reasons:
                # Rückfragegrund: nie automatisch exportieren, auch nicht bei Auto-Export.
                reason = "; ".join(blockers.reasons)
                if self.repo.set_review(invoice_id, reason):
                    self.repo.add_invoice_event(
                        invoice_id, InvoiceEventType.SEVDESK_REVIEW, reason
                    )
                continue
            if not was_queued:
                self.repo.set_sevdesk_status(invoice_id, SevdeskStatus.QUEUED)
                self.repo.add_invoice_event(invoice_id, InvoiceEventType.SEVDESK_QUEUED)
            if auto_export and sync_available:
                outcome = await self.export_invoice(invoice_id)
                if outcome.status != ExportStatus.EXPORTED:
                    log.info(
                        "Auto-Export Rechnung %s: %s (%s)",
                        invoice_id,
                        outcome.status.value,
                        outcome.message,
                    )
        return stats

    def _blockers_for(self, inv) -> ExportBlockers:
        """``export_blockers`` mit den aktuellen Treffern und dem lokalen Belegabzug."""
        matches = self.repo.list_matches([inv.id])
        refs = {m.voucher_id for m in matches} | {
            v.strip()
            for v in (inv.sevdesk_voucher_id, inv.paperless_voucher_ref)
            if v and v.strip()
        }
        in_cache = {v for v in refs if self.repo.get_voucher(v) is not None}
        return export_blockers(
            inv, matches, in_cache, context_label=self.settings.sevdesk_context_label
        )

    def _add_event_once(
        self, invoice_id: int, event_type: InvoiceEventType, message: str
    ) -> None:
        """Schreibt das Ereignis nur, wenn das letzte gleichartige nicht dieselbe Meldung trägt."""
        last = next(
            (
                e
                for e in reversed(self.repo.list_invoice_events(invoice_id))
                if e["event_type"] == event_type.value
            ),
            None,
        )
        if last is None or last["message"] != message:
            self.repo.add_invoice_event(invoice_id, event_type, message)

    def queue_for_export(
        self, invoice_id: int, actor: str | None = None
    ) -> tuple[str, str]:
        """Merkt eine Rechnung für den SevDesk-Export vor (ohne zu exportieren), mit denselben
        Regeln wie der Tag-Weg: aus ``none`` wird ``queued``, eine harte Sperre verhindert
        das Vormerken, ein Rückfragegrund (z. B. mögliche Dublette) ergibt ``review``.

        Rückgabe ``(Ergebnis, Text)`` mit Ergebnis ``queued``, ``review``, ``blocked``,
        ``unchanged`` (Status war schon ein anderer) oder ``unknown`` (Rechnung fehlt).
        ``actor`` nennt den Auslöser im Ereignis.
        """
        inv = self.repo.get_invoice(invoice_id)
        if inv is None:
            return "unknown", "Rechnung nicht gefunden"
        suffix = f" ({actor})" if actor else ""
        if inv.sevdesk_status != SevdeskStatus.NONE:
            return "unchanged", f"Status ist bereits ‚{inv.sevdesk_status.value}‘"
        blockers = self._blockers_for(inv)
        if blockers.hard:
            self._add_event_once(
                invoice_id,
                InvoiceEventType.SEVDESK_REVIEW,
                f"nicht vorgemerkt: {blockers.hard}{suffix}",
            )
            return "blocked", blockers.hard
        if blockers.reasons:
            reason = "; ".join(blockers.reasons)
            if self.repo.set_review(invoice_id, reason):
                self.repo.add_invoice_event(
                    invoice_id, InvoiceEventType.SEVDESK_REVIEW, reason + suffix
                )
            return "review", reason
        self.repo.set_sevdesk_status(invoice_id, SevdeskStatus.QUEUED)
        self.repo.add_invoice_event(
            invoice_id, InvoiceEventType.SEVDESK_QUEUED, f"durch {actor}" if actor else None
        )
        return "queued", "vorgemerkt"

    def dismiss_invoice(self, invoice_id: int) -> bool:
        """Verwirft einen Prüffall (Status ``dismissed``, Ereignis) für die Oberfläche.

        Wirkungslos (``False``) bei ``exported``/``exporting``/``uncertain``. ``dismissed``
        wird vom Tag-Weg nicht erneut vorgemerkt.
        """
        if not self.repo.dismiss(invoice_id):
            return False
        self.repo.add_invoice_event(invoice_id, InvoiceEventType.SEVDESK_DISMISSED)
        return True

    async def _correspondent_name(
        self,
        client: PaperlessClient,
        doc: PaperlessDocument,
        corr_map: dict[int, str] | None = None,
    ) -> str | None:
        """Löst den Korrespondentennamen eines Dokuments auf.

        ``corr_map`` ist optional: Ist eine (je Lauf gebaute) Karte übergeben und enthält
        sie die ID, wird sie ohne HTTP-Aufruf benutzt. Fehlt die ID in der Karte (z.B. ein
        Korrespondent, der nach dem Bau der Karte angelegt wurde) oder wird gar keine Karte
        übergeben — wie beim Einzelvorschlag für genau ein Dokument —, greift der bisherige
        Einzelabruf als Rückfall, damit der Name nicht stillschweigend verloren geht.
        """
        result = await self._correspondent_for_sync(client, doc, corr_map)
        return None if isinstance(result, _Unset) else result

    async def _correspondent_for_sync(
        self,
        client: PaperlessClient,
        doc: PaperlessDocument,
        corr_map: dict[int, str] | None = None,
    ) -> str | None | _Unset:
        """Wie ``_correspondent_name``, trennt aber „kein Korrespondent“ von „nicht auflösbar“.

        ``None``: das Dokument hat keinen Korrespondenten. ``_UNSET``: er hat einen, der Name
        ist aber nicht zu ermitteln (jede Ausnahme des Einzelabrufs, auch HTTP 404) — der
        Rechnungs-Sync lässt den gespeicherten Namen dann stehen, statt ihn zu leeren.
        """
        if not doc.correspondent_id:
            return None
        if corr_map is not None and doc.correspondent_id in corr_map:
            return corr_map[doc.correspondent_id]
        try:
            return await client.get_correspondent_name(doc.correspondent_id)
        except Exception as exc:
            log.warning(
                "Korrespondent %s nicht auflösbar: %s", doc.correspondent_id, type(exc).__name__
            )
            return _UNSET

    async def _extract_and_store(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        invoice_id: int,
        doc: PaperlessDocument,
        corr_map: dict[int, str],
    ) -> None:
        try:
            pdata, source = await self._extract_payment(client, doc, corr_map)
        except Exception:
            log.exception("GiroCode-Extraktion für Dokument %s fehlgeschlagen", doc.id)
            self.repo.set_giro_data(
                invoice_id, creditor_name=None, iban=None, bic=None, amount=None,
                currency="EUR", purpose=None, source="error", giro_status=GiroStatus.FAILED,
            )
            return
        status = GiroStatus.READY if valid_iban(pdata.iban) else GiroStatus.FAILED
        self.repo.set_giro_data(
            invoice_id,
            creditor_name=pdata.creditor_name,
            iban=pdata.iban,
            bic=pdata.bic,
            amount=pdata.amount,
            currency=pdata.currency,
            purpose=pdata.purpose,
            source=source,
            giro_status=status,
        )
        self.repo.add_invoice_event(
            invoice_id,
            InvoiceEventType.GIRO_EXTRACTED,
            f"Quelle={source}, IBAN={'ok' if valid_iban(pdata.iban) else 'fehlt'}",
        )
        if status == GiroStatus.READY:
            await self._write_back_giro(client, ids, doc.id, pdata)

    async def _extract_payment(
        self, client: PaperlessClient, doc: PaperlessDocument, corr_map: dict[int, str]
    ) -> tuple[PaymentData, str]:
        content, filename = await client.download_original(doc.id)
        pdata: PaymentData | None = None
        source = "ocr"
        if filename.lower().endswith(".xml"):
            pdata = extract_from_einvoice_xml(content)
            source = "einvoice"
        else:
            embedded = extract_embedded_invoice_xml(content)
            if embedded:
                pdata = extract_from_einvoice_xml(embedded)
                source = "einvoice"

        creditor = None
        if self.settings.girocode_creditor_from_correspondent and doc.correspondent_id:
            creditor = await self._correspondent_name(client, doc, corr_map)

        if pdata is None or not pdata.iban:
            ocr = extract_from_ocr_text(doc.content, fallback_creditor=creditor)
            if pdata is None:
                return ocr, "ocr"
            # E-Rechnung lieferte keine IBAN: OCR-Fallback ergänzen.
            pdata.iban = pdata.iban or ocr.iban
            pdata.amount = pdata.amount if pdata.amount is not None else ocr.amount

        if not pdata.creditor_name:
            pdata.creditor_name = creditor
        return pdata, source

    # ---- SevDesk-Belegabzug und Abgleich ----------------------------------

    async def sync_vouchers(self) -> bool:
        """Ruft alle Belege aus SevDesk ab und berechnet danach den Abgleich neu.

        Läuft nur bei aktivem SevDesk-Export und höchstens einmal gleichzeitig (Worker-Takt
        und „Abgleich aktualisieren“ können sich überlappen). Der Abzug wird ausschließlich
        nach einem VOLLSTÄNDIG durchgelaufenen Abruf ersetzt; scheitert der Abruf (auch
        mitten im Blättern), bleibt der alte Abzug stehen und der Fehler landet im
        Sync-Zustand. Wirft nie nach außen. Liefert ``True`` bei Erfolg.
        """
        if not self.sevdesk_enabled:
            return False
        async with self._voucher_lock:
            try:
                async with self._sevdesk() as sev:
                    vouchers = await sev.list_vouchers()
                deleted = self.repo.replace_vouchers(vouchers)
                self.repo.set_sevdesk_sync_success()
            except Exception as exc:
                log.exception("Abruf der SevDesk-Belege fehlgeschlagen")
                try:
                    self.repo.set_sevdesk_sync_error(f"{type(exc).__name__}: {exc}"[:500])
                except Exception:
                    log.exception("SevDesk-Abrufzustand konnte nicht gespeichert werden")
                self.repo.notify_vouchers()
                return False
            log.info(
                "SevDesk-Belege abgerufen: %s Belege, %s entfernt", len(vouchers), deleted
            )
            try:
                self.recompute_matches()
            except Exception:
                log.exception("Neuberechnung des Belegabgleichs fehlgeschlagen")
            self.repo.notify_vouchers()
            return True

    def recompute_matches(self) -> int:
        """Berechnet die automatischen Treffer aus Rechnungen und lokalem Abzug neu.

        Ohne SevDesk-Aufruf (nach dem Rechnungs-Sync, nach Nutzerentscheidungen, nach einem
        Export). Ohne bisher erfolgreichen Abruf passiert nichts — ein Teilabzug würde
        sonst „kein Treffer“ behaupten. Rechnungen, deren Treffer sich geändert haben,
        erhalten ein Ereignis (das auch deren Detailseite per SSE auffrischt). Liefert die
        Zahl dieser Rechnungen.
        """
        if self.repo.get_sevdesk_sync_state().last_success_at is None:
            return 0
        s = self.settings
        existing = self.repo.list_matches()
        matches = compute_matches(
            self.repo.list_invoices(limit=_ALL_INVOICES),
            self.repo.list_vouchers(),
            existing,
            window_days=s.sevdesk_match_window_days,
            min_score=s.sevdesk_match_min_score,
        )
        self.repo.replace_auto_matches(matches)

        def auto_pairs(items) -> set[tuple[int, str, str]]:
            return {
                (m.invoice_id, m.voucher_id, m.kind.value)
                for m in items
                if m.kind in (MatchKind.ID, MatchKind.SIMILAR)
            }

        changed = {
            pair[0]
            for pair in auto_pairs(existing) ^ auto_pairs(self.repo.list_matches())
        }
        for invoice_id in sorted(changed):
            self.repo.add_invoice_event(invoice_id, InvoiceEventType.VOUCHERS_SYNCED)
        if changed:
            self.repo.notify_vouchers()
        return len(changed)

    def decide_voucher_match(
        self, invoice: PaperlessInvoice, voucher_id: str, confirmed: bool
    ) -> MatchDecision:
        """Hält fest, ob ein ähnlicher Beleg derselbe (``confirmed``) oder ein anderer ist, und
        berechnet danach den Abgleich neu. Gemeinsam für Web-Route und App-Schnittstelle.

        Nur ein offener ähnlicher Treffer ist entscheidbar (keine Sperre durch erfundene IDs);
        steht die gleiche Entscheidung schon, ändert sich nichts. Wird ein unklarer Export
        bestätigt, gilt der Beleg als dessen Export.
        """
        invoice_id = invoice.id
        wanted = MatchKind.CONFIRMED if confirmed else MatchKind.REJECTED
        pair_kinds = {
            m.kind for m in self.repo.list_matches([invoice_id]) if m.voucher_id == voucher_id
        }
        if wanted in pair_kinds:
            return MatchDecision.ALREADY
        if MatchKind.SIMILAR not in pair_kinds:
            return MatchDecision.NOT_OPEN
        if self.repo.decide_match(invoice_id, voucher_id, confirmed):
            self.repo.add_invoice_event(
                invoice_id,
                InvoiceEventType.MATCH_CONFIRMED if confirmed else InvoiceEventType.MATCH_REJECTED,
                f"Beleg {voucher_id}",
            )
            if confirmed and invoice.sevdesk_status == SevdeskStatus.UNCERTAIN:
                # Unklarer Export aufgelöst: der bestätigte Beleg IST der Export dieser Rechnung.
                self.repo.set_sevdesk_status(
                    invoice_id, SevdeskStatus.EXPORTED, voucher_id=voucher_id
                )
                self.repo.add_invoice_event(
                    invoice_id,
                    InvoiceEventType.SEVDESK_EXPORTED,
                    f"Beleg {voucher_id} (als unklaren Export bestätigt)",
                )
            self.recompute_matches()
            self.repo.notify_vouchers()
        return MatchDecision.DECIDED

    # ---- UI-Aktionen -----------------------------------------------------

    async def save_giro_edits(
        self,
        invoice_id: int,
        *,
        creditor_name: str | None,
        iban: str | None,
        bic: str | None,
        amount: float | None,
        purpose: str | None,
    ) -> None:
        inv = self.repo.get_invoice(invoice_id)
        if inv is None:
            return
        pdata = PaymentData(
            creditor_name=creditor_name,
            iban=iban,
            bic=bic,
            amount=amount,
            currency=inv.currency,
            purpose=purpose,
        )
        self.repo.set_giro_data(
            invoice_id,
            creditor_name=pdata.creditor_name,
            iban=pdata.iban,
            bic=pdata.bic,
            amount=pdata.amount,
            currency=pdata.currency,
            purpose=pdata.purpose,
            source="manual",
            giro_status=GiroStatus.EDITED if valid_iban(pdata.iban) else GiroStatus.FAILED,
        )
        self.repo.add_invoice_event(invoice_id, InvoiceEventType.GIRO_EDITED)
        if self.enabled and valid_iban(pdata.iban):
            try:
                async with self._paperless() as client:
                    ids = await self._resolve(client)
                    await self._write_back_giro(client, ids, inv.paperless_id, pdata)
            except Exception:
                log.exception("Rückschrieb der GiroCode-Daten fehlgeschlagen")

    async def export_invoice(
        self, invoice_id: int, confirmed: bool = False, actor: str | None = None
    ) -> ExportOutcome:
        """Exportiert eine Rechnung nach SevDesk und meldet das Ergebnis als ``ExportOutcome``.

        Ablauf: Rechnung und aktuelle Treffer laden, ``export_blockers`` auswerten.
        - harte Sperre → ``blocked``, am Status ändert sich NICHTS (auch nicht bei
          ``none``/``queued``/``review``);
        - Rückfragegründe ohne ``confirmed`` → ``needs_confirmation``, nichts exportiert;
        - sonst Claim und Export wie bisher (``failed`` retrybar, ``uncertain`` nicht).

        ``actor`` (z. B. ``agent:<name>``) nennt den Auslöser im Ereignis des erfolgreichen
        Exports; ohne Angabe bleibt der Text unverändert.
        """
        inv = self.repo.get_invoice(invoice_id)
        if inv is None:
            return ExportOutcome(ExportStatus.SKIPPED, "Rechnung nicht gefunden")
        blockers = self._blockers_for(inv)
        if blockers.hard:
            return ExportOutcome(ExportStatus.BLOCKED, blockers.hard)
        if blockers.reasons and not confirmed:
            return ExportOutcome(
                ExportStatus.NEEDS_CONFIRMATION,
                "Rückfrage nötig: " + "; ".join(blockers.reasons),
                reasons=list(blockers.reasons),
            )
        if not self.sevdesk_enabled:
            message = "SevDesk-Export ist deaktiviert"
            self.repo.set_sevdesk_status(invoice_id, SevdeskStatus.FAILED, error_message=message)
            return ExportOutcome(ExportStatus.FAILED, message)
        # Atomarer Claim: verhindert Doppel-Belege bei gleichzeitigen oder wiederholten
        # Export-Aufrufen (UI-Doppelklick, Auto-Export trifft auf manuellen Klick, Re-Sync).
        if not self.repo.claim_for_export(invoice_id):
            log.info(
                "SevDesk-Export übersprungen — Rechnung %s bereits exportiert oder in Arbeit",
                invoice_id,
            )
            return ExportOutcome(ExportStatus.SKIPPED, "bereits exportiert oder in Arbeit")
        # Datei laden + Temp-Upload erzeugen noch KEINEN Beleg → Fehler sind eindeutig
        # retrybar (Status failed).
        try:
            async with self._paperless() as client:
                content, filename = await client.download_original(inv.paperless_id)
            mime = mimetypes.guess_type(filename)[0] or "application/pdf"
            async with self._sevdesk() as sev:
                temp_name = await sev.upload_temp_file(content, filename, mime)
        except Exception as exc:
            log.exception("SevDesk-Vorbereitung für Rechnung %s fehlgeschlagen", invoice_id)
            self._mark_export_failed(invoice_id, exc)
            return ExportOutcome(ExportStatus.FAILED, str(exc)[:200])

        # Betrag nur bei gesichertem Wert (automatisch ermittelt oder manuell bestätigt) UND
        # konfiguriertem Konto: SevDesk braucht für die Summe eine Belegposition mit Konto
        # (Design 9). Nur dann geht die Summe wirklich mit — sonst bleibt der Beleg ohne.
        account = self.settings.sevdesk_account_datev_id
        amount = (
            inv.amount
            if inv.giro_status in (GiroStatus.READY, GiroStatus.EDITED)
            else None
        )
        position_sent = amount is not None and bool(account)
        sent_amount = amount if position_sent else None

        # saveVoucher legt den Beleg an. Hier ist die Fehlerklassifizierung entscheidend:
        # - HTTPStatusError = Server hat abgelehnt → kein Beleg → retrybar (failed).
        # - alles andere (Transportfehler/Timeout, fehlende Beleg-ID in 200) = mehrdeutig,
        #   der Beleg könnte angelegt worden sein → NICHT auto-retrybar (uncertain).
        try:
            async with self._sevdesk() as sev:
                result = await sev.save_voucher_from_temp(
                    temp_name,
                    description=inv.title or filename,
                    # Pflichtangaben des Belegs: ohne sie lehnt SevDesk mit HTTP 422 ab.
                    voucher_date=inv.document_date,
                    supplier_name=inv.creditor_name or inv.correspondent,
                    currency=inv.currency,
                    amount=amount,
                    account_datev_id=account,
                )
        except httpx.HTTPStatusError as exc:
            # Nur eindeutige Client-Ablehnungen (4xx) sind retrybar — dabei wurde kein Beleg
            # angelegt. 5xx ist mehrdeutig, weil der Server den Beleg evtl. schon erzeugt hat,
            # bevor die Fehlerantwort kam → kein Auto-Retry.
            status = exc.response.status_code
            if status < 500:
                log.warning(
                    "SevDesk lehnte Beleg für Rechnung %s ab (HTTP %s)", invoice_id, status
                )
                self._mark_export_failed(invoice_id, exc)
                return ExportOutcome(ExportStatus.FAILED, str(exc)[:200])
            log.warning(
                "SevDesk-Serverfehler (HTTP %s) für Rechnung %s — mehrdeutig",
                status,
                invoice_id,
            )
            self._mark_export_uncertain(invoice_id, exc)
            return ExportOutcome(ExportStatus.UNCERTAIN, str(exc)[:200])
        except Exception as exc:
            log.exception(
                "SevDesk-Export für Rechnung %s mehrdeutig fehlgeschlagen", invoice_id
            )
            self._mark_export_uncertain(invoice_id, exc)
            return ExportOutcome(ExportStatus.UNCERTAIN, str(exc)[:200])

        self.repo.set_sevdesk_status(
            invoice_id, SevdeskStatus.EXPORTED, voucher_id=result.voucher_id
        )
        self.repo.add_invoice_event(
            invoice_id,
            InvoiceEventType.SEVDESK_EXPORTED,
            f"Beleg {result.voucher_id}" + (f" ({actor})" if actor else ""),
        )
        # Den neuen Beleg sofort in den Abzug übernehmen, damit der sichere Treffer ohne
        # Warten auf den nächsten Abruf da ist. Scheitert das, ist der Export trotzdem
        # gelungen — der nächste Abruf holt den Beleg dann nach.
        try:
            self.repo.upsert_voucher(
                SevdeskVoucher(
                    voucher_id=result.voucher_id,
                    voucher_date=_as_iso_date(inv.document_date),
                    supplier_name=inv.creditor_name or inv.correspondent,
                    # Mit Position führt SevDesk den Beleg mit dem gesendeten Betrag; ohne
                    # Position steht er auf 0 — dann kommt der echte Betrag erst mit dem
                    # nächsten Abruf.
                    sum_gross=sent_amount,
                    currency=inv.currency,
                    description=inv.title or filename,
                    status="50",
                )
            )
            self.recompute_matches()
            self.repo.notify_vouchers()
        except Exception:
            log.exception("Beleg %s konnte nicht in den Abzug übernommen werden", result.voucher_id)
        if self.enabled:
            try:
                await self._write_back_export(
                    invoice_id, inv.paperless_id, result.voucher_id, result.link
                )
                self.repo.mark_written_back(invoice_id)
                self.repo.add_invoice_event(invoice_id, InvoiceEventType.WRITTEN_BACK)
            except Exception as exc:
                # written_back_at bleibt leer: der nächste Sync holt den Rückschrieb nach.
                # Der Fehler steht zusätzlich als Ereignis an der Rechnung (Spec: sichtbar).
                log.exception("Rückschrieb des SevDesk-Exports fehlgeschlagen")
                self._add_event_once(
                    invoice_id, InvoiceEventType.WRITE_BACK_FAILED, _write_back_error(exc)
                )
        return ExportOutcome(
            ExportStatus.EXPORTED, f"Beleg {result.voucher_id}", voucher_id=result.voucher_id
        )

    async def export_invoices(
        self, invoice_ids: list[int]
    ) -> list[tuple[int, ExportOutcome]]:
        """Mehrfachexport: sequenziell, nur Rechnungen ohne harte Sperre und ohne Rückfragegrund.

        Alle anderen (Sperre oder Rückfragegrund) werden NICHT exportiert und kommen als
        ``skipped`` mit Grund in ``message``/``reasons`` zurück. Fehlgeschlagene und
        unklare Exporte behalten ihren Status (``failed``/``uncertain``).
        """
        results: list[tuple[int, ExportOutcome]] = []
        for invoice_id in invoice_ids:
            try:
                outcome = await self.export_invoice(invoice_id, confirmed=False)
            except Exception as exc:
                log.exception("Mehrfachexport: Rechnung %s fehlgeschlagen", invoice_id)
                outcome = ExportOutcome(ExportStatus.FAILED, str(exc)[:200])
            if outcome.status in (ExportStatus.BLOCKED, ExportStatus.NEEDS_CONFIRMATION):
                outcome = ExportOutcome(
                    ExportStatus.SKIPPED,
                    outcome.message,
                    reasons=outcome.reasons or [outcome.message],
                )
            results.append((invoice_id, outcome))
        return results

    def _mark_export_failed(self, invoice_id: int, exc: Exception) -> None:
        """Eindeutiger Fehlschlag ohne angelegten Beleg → retrybar (Status failed)."""
        self.repo.set_sevdesk_status(
            invoice_id, SevdeskStatus.FAILED, error_message=str(exc)[:500]
        )
        self.repo.add_invoice_event(invoice_id, InvoiceEventType.SEVDESK_FAILED, str(exc)[:200])

    def _mark_export_uncertain(self, invoice_id: int, exc: Exception) -> None:
        """Mehrdeutiger Fehlschlag — Beleg könnte angelegt sein → kein Auto-Retry (uncertain)."""
        self.repo.set_sevdesk_status(
            invoice_id,
            SevdeskStatus.UNCERTAIN,
            error_message=(
                "Mehrdeutiger Fehler beim Anlegen des Belegs — in SevDesk prüfen, ob der "
                f"Beleg existiert, bevor erneut exportiert wird. Ursache: {str(exc)[:300]}"
            ),
        )
        self.repo.add_invoice_event(
            invoice_id, InvoiceEventType.SEVDESK_FAILED, f"mehrdeutig: {str(exc)[:180]}"
        )

    async def set_paid(self, invoice_id: int, paid: bool, actor: str | None = None) -> None:
        """Markiert als überwiesen oder hebt es auf; ``actor`` nennt den Auslöser (Agent) im
        Ereignis und in der Paperless-Notiz, ohne Angabe bleibt alles wie bisher."""
        inv = self.repo.get_invoice(invoice_id)
        if inv is None:
            return
        suffix = f" ({actor})" if actor else ""
        self.repo.set_paid(invoice_id, paid)
        self.repo.add_invoice_event(
            invoice_id,
            InvoiceEventType.MARKED_PAID,
            ("überwiesen" if paid else "zurückgesetzt") + suffix,
        )
        if self.enabled:
            try:
                async with self._paperless() as client:
                    ids = await self._resolve(client)
                    if ids.get("cf_paid") is not None:
                        await client.set_custom_fields(
                            inv.paperless_id, {ids["cf_paid"]: paid}
                        )
                    if paid and ids.get("tag_paid") is not None:
                        await client.add_tags(inv.paperless_id, [ids["tag_paid"]])
                    await client.add_note(
                        inv.paperless_id,
                        (
                            "Als überwiesen markiert (Lector)"
                            if paid
                            else "Überweisung zurückgesetzt"
                        )
                        + suffix,
                    )
            except Exception:
                log.exception("Rückschrieb 'überwiesen' fehlgeschlagen")

    async def fetch_preview(self, invoice_id: int) -> tuple[bytes, str] | None:
        """Lädt die Dokumentvorschau einer Rechnung über Paperless (für den UI-Proxy).

        Gibt ``None`` zurück, wenn die Rechnung unbekannt ist oder die Paperless-
        Anbindung nicht konfiguriert ist.
        """
        if not self.enabled:
            return None
        inv = self.repo.get_invoice(invoice_id)
        if inv is None:
            return None
        async with self._paperless() as client:
            return await client.download_preview(inv.paperless_id)

    # ---- Empfänger-Zuordnung --------------------------------------------

    async def _recipient_field_cached(self, client: PaperlessClient) -> SelectField | None:
        if not self._recipient_field_resolved:
            self._recipient_field = await client.resolve_select_field(self.settings.cf_recipient)
            self._recipient_field_resolved = True
        return self._recipient_field

    async def _names(
        self, client: PaperlessClient, kind: str, need: Iterable[int] = ()
    ) -> dict[int, str]:
        """Liefert die Namensliste ``{id: name}`` der Art ``kind`` aus dem Zwischenspeicher.

        Geladen wird neu, wenn die Liste älter als ``NAME_CACHE_TTL`` ist oder eine der in
        ``need`` genannten IDs fehlt (z. B. ein Tag, der seit dem letzten Abruf neu
        entstand) — dann genau einmal je Aufruf. Bleibt eine ID auch danach unbekannt, löst
        der Aufrufer sie als ``#<id>`` auf, und ``NAME_MISS_TTL`` Sekunden lang löst diese ID
        kein weiteres Neuladen aus.
        """
        now = time.monotonic()
        entry = self._name_cache.get(kind)
        if entry is not None and now - entry[0] < NAME_CACHE_TTL:
            unknown = [
                i
                for i in need
                if i not in entry[1]
                and now - self._name_misses.get((kind, i), -NAME_MISS_TTL) >= NAME_MISS_TTL
            ]
            if not unknown:
                return entry[1]
        if kind == "field":
            # Eine Abfrage liefert Namen und Select-Optionen.
            definitions = await client.list_custom_fields()
            mapping = {
                int(f["id"]): str(f.get("name") or "")
                for f in definitions
                if f.get("id") is not None
            }
            self._field_options = _select_options_of(definitions)
        else:
            mapping = await getattr(client, _NAME_LOADERS[kind])()
        loaded = time.monotonic()
        self._name_cache[kind] = (loaded, mapping)
        for i in need:
            if i not in mapping:
                self._name_misses[(kind, i)] = loaded
        return mapping

    def clear_names(self, kind: str) -> None:
        """Verwirft die zwischengespeicherte Namensliste der Art (correspondent, document_type,
        tag) samt ihrer Fehltreffer, nach dem Zusammenführen von Stammdaten."""
        self._name_cache.pop(kind, None)
        for key in [k for k in self._name_misses if k[0] == kind]:
            del self._name_misses[key]

    def clear_correspondent_names(self) -> None:
        """Verwirft die zwischengespeicherte Korrespondenten-Namensliste (nach Zusammenführen)."""
        self.clear_names("correspondent")

    async def master_data(self) -> dict[str, list[tuple[int, str]]]:
        """Korrespondenten, Dokumenttypen und Tags als ``[(id, name)]``, nach Namen sortiert
        (aus dem Zwischenspeicher der Namenslisten, siehe ``_names``)."""

        def by_name(names: dict[int, str]) -> list[tuple[int, str]]:
            return sorted(names.items(), key=lambda item: (item[1].casefold(), item[0]))

        async with self._paperless() as client:
            corr = await self._names(client, "correspondent")
            types = await self._names(client, "document_type")
            tags = await self._names(client, "tag")
        return {
            "correspondents": by_name(corr),
            "document_types": by_name(types),
            "tags": by_name(tags),
        }

    async def _corr_map_cached(self, client: PaperlessClient) -> dict[int, str]:
        return await self._names(client, "correspondent")

    async def load_document_view(self, paperless_id: int) -> DocumentView | None:
        """Liest ein Paperless-Dokument samt Notizen und löst alle Namen auf.

        Dokument und Notizen laufen parallel. Kennt Paperless das Dokument nicht oder gibt es
        für Lectors Zugang nicht frei (404/403), kommt ``None`` zurück; jeder andere Fehler
        (Paperless nicht erreichbar, 5xx) läuft als Ausnahme durch.
        """
        if not self.view_enabled:
            return None
        async with self._paperless() as client:
            doc_res, notes_res = await asyncio.gather(
                client.get_document(paperless_id),
                client.get_note_entries(paperless_id),
                return_exceptions=True,
            )
            if isinstance(doc_res, httpx.HTTPStatusError) and doc_res.response.status_code in (
                403,
                404,
            ):
                return None
            if isinstance(doc_res, BaseException):
                raise doc_res
            if isinstance(notes_res, BaseException):
                raise notes_res
            doc: PaperlessDocument = doc_res
            field_ids = [
                int(cf["field"]) for cf in doc.custom_fields if cf.get("field") is not None
            ]
            corr_ids = [doc.correspondent_id] if doc.correspondent_id else []
            type_ids = [doc.document_type_id] if doc.document_type_id else []
            corr, types, tags, fields, recipient_field = await asyncio.gather(
                self._names(client, "correspondent", corr_ids),
                self._names(client, "document_type", type_ids),
                self._names(client, "tag", doc.tag_ids),
                self._names(client, "field", field_ids),
                self._recipient_field_cached(client),
            )

        current_recipient = None
        values: list[CustomFieldValue] = []
        for cf in doc.custom_fields:
            if cf.get("field") is None:
                continue
            fid = int(cf["field"])
            value = cf.get("value")
            if recipient_field is not None and fid == recipient_field.field_id:
                current_recipient = recipient_field.id_to_label.get(str(value)) if value else None
                value = current_recipient
            options = self._field_options.get(fid)
            if options is not None and value not in (None, "", []):
                value = options.get(str(value), value)
            values.append(
                CustomFieldValue(
                    name=fields.get(fid) or f"#{fid}", value=_format_field_value(value)
                )
            )
        return DocumentView(
            paperless_id=doc.id,
            title=doc.title or f"#{doc.id}",
            correspondent=(
                (corr.get(doc.correspondent_id) or f"#{doc.correspondent_id}")
                if doc.correspondent_id
                else None
            ),
            document_type=(
                (types.get(doc.document_type_id) or f"#{doc.document_type_id}")
                if doc.document_type_id
                else None
            ),
            created=_parse_paperless_date(doc.created),
            added=_parse_paperless_date(doc.added),
            archive_serial_number=doc.archive_serial_number,
            page_count=doc.page_count,
            tags=[tags.get(t) or f"#{t}" for t in doc.tag_ids],
            custom_fields=values,
            notes=notes_res,
            invoice=self.repo.get_invoice_by_paperless(doc.id),
            recipient_field_present=recipient_field is not None,
            recipient_options=recipient_field.labels if recipient_field else [],
            current_recipient=current_recipient,
        )

    async def fetch_document_preview(self, paperless_id: int) -> tuple[bytes, str] | None:
        """Lädt die Vorschau eines beliebigen Paperless-Dokuments (für den UI-Proxy).

        Anders als ``fetch_preview`` ohne Rechnungs-Lookup (Design D3). ``None``, wenn die
        Anbindung fehlt oder Paperless das Dokument nicht kennt bzw. nicht freigibt.
        """
        if not self.view_enabled:
            return None
        async with self._paperless() as client:
            try:
                return await client.download_preview(paperless_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (403, 404):
                    return None
                raise

    @property
    def recipient_options(self) -> list[str]:
        return self._recipient_field.labels if self._recipient_field else []

    def recipient_option_available(self, label: str) -> bool | None:
        """Ob die Kontext-Option im Empfänger-Feld existiert — ohne Paperless-Aufruf.

        Liest nur den im Prozess gecachten Feldzustand (gefüllt vom Sync bzw. der
        Empfänger-Verwaltung). ``None`` = noch nicht aufgelöst, also unbekannt; die Übersicht
        nimmt die Option dann als vorhanden an. ``False`` nur, wenn das Feld aufgelöst ist
        und die Option sicher fehlt (oder das Feld selbst fehlt).
        """
        if not self._recipient_field_resolved:
            return None
        if self._recipient_field is None:
            return False
        return any(same_label(label, option) for option in self._recipient_field.label_to_id)

    async def count_missing_recipients(self) -> int:
        """Zählt Dokumente ohne gesetzten Empfänger (nur der Zähler, keine Seiteninhalte)."""
        async with self._paperless() as client:
            field = await self._recipient_field_cached(client)
            if field is None:
                return 0
            page = await client.search_documents(
                page=1, page_size=1, missing_field_id=field.field_id
            )
            return page.count

    async def list_recipient_documents(
        self, *, page: int = 1, search: str | None = None, only_missing: bool = False
    ) -> tuple[list[RecipientRow], DocumentPage, SelectField | None]:
        async with self._paperless() as client:
            field = await self._recipient_field_cached(client)
            missing_id = field.field_id if (only_missing and field) else None
            page_obj = await client.search_documents(
                page=page,
                page_size=RECIPIENT_PAGE_SIZE,
                query=search,
                missing_field_id=missing_id,
            )
            corr = await self._corr_map_cached(client)
            caches = self.repo.get_recipient_caches([d.id for d in page_obj.documents])
            rows: list[RecipientRow] = []
            for d in page_obj.documents:
                current = None
                if field:
                    opt_id = client.select_value(d, field.field_id)
                    current = field.id_to_label.get(opt_id) if opt_id else None
                rows.append(
                    RecipientRow(
                        paperless_id=d.id,
                        title=d.title or f"#{d.id}",
                        correspondent=(
                            corr.get(d.correspondent_id) if d.correspondent_id else None
                        ),
                        document_date=_parse_paperless_date(d.created),
                        current_recipient=current,
                        cache=caches.get(d.id),
                    )
                )
            return rows, page_obj, field

    async def recipient_list_context(
        self,
        page: int,
        q: str | None,
        missing: bool,
        *,
        doc: int | None = None,
    ) -> dict:
        """Kontext der Empfängerliste (Zeilen, Optionen, Seitenzahlen) ohne Request.

        Gemeinsamer Aufbau von Web und App-Schnittstelle (Change app-schnittstelle-alltag D2);
        die Weboberfläche ergänzt den Batch-Status. Rückgabe: ``rows`` (`RecipientRow`),
        ``options`` (Empfänger-Bezeichnungen), ``field_present``, ``total_pages``,
        ``count``, ``page`` (tatsächlich angezeigte Seite), ``filters``, ``fragment_query``
        und die Schalter für Oberfläche und Seitenleiste.
        """
        rows, page_obj, field = await self.list_recipient_documents(
            page=page, search=q, only_missing=missing
        )
        frag = {"q": q or "", "missing": "1" if missing else "", "page": page_obj.page}
        return {
            "rows": rows,
            "options": field.labels if field else [],
            "field_present": field is not None,
            "total_pages": page_obj.total_pages,
            "count": page_obj.count,
            "fragment_query": urlencode(frag),
            "feature_llm": self.recipient_llm_enabled,
            "recipient_enabled": self.recipient_enabled,
            # Grundkontext, den BEIDE Templates brauchen — auch das Zeilen-Fragment ohne
            # Batch-Status.
            "page": page_obj.page,
            "filters": {"q": q or "", "missing": missing},
            # Seitenleiste: die Liste selbst setzt die Anbindung voraus.
            "panel_enabled": True,
            "current_doc": doc,
        }

    async def list_archive(
        self,
        *,
        page: int = 1,
        query: str | None = None,
        correspondent: int | None = None,
        document_type: int | None = None,
        tag_ids: Iterable[int] = (),
        created_from: str | None = None,
        created_to: str | None = None,
        sort: str = ARCHIVE_SORTS[0],
    ) -> ArchivePage:
        """Liest eine Archivseite aus Paperless (Suche, Filter, Sortierung) samt Namen.

        Filter-IDs, die Paperless nicht kennt, und unbekannte Sortierwerte werden verworfen
        statt als Fehler zu enden. Die Herkunft aus Lector kommt für alle Zeilen der Seite aus
        einer Sammelabfrage (jüngster Vorgang je Dokument). Netzwerkfehler laufen als
        ``httpx.HTTPError`` durch.
        """
        tag_wanted = list(dict.fromkeys(tag_ids))
        async with self._paperless() as client:
            # Filter-IDs kommen aus der Adresse und sind damit fremde Eingaben: Sie werden nur
            # gegen die zwischengespeicherten Listen geprüft und lösen kein Neuladen aus, sonst
            # könnte jede erfundene ID einen Abruf bei Paperless und einen Cache-Eintrag
            # erzwingen. Neu geladen wird nur für IDs, die Paperless selbst liefert (unten).
            corr = await self._names(client, "correspondent")
            types = await self._names(client, "document_type")
            tags = await self._names(client, "tag")
            if correspondent is not None and correspondent not in corr:
                correspondent = None
            if document_type is not None and document_type not in types:
                document_type = None
            tag_wanted = [t for t in tag_wanted if t in tags]
            if sort not in ARCHIVE_SORTS:
                sort = ARCHIVE_SORTS[0]

            async def fetch(number: int) -> DocumentPage:
                return await client.search_documents(
                    page=number,
                    page_size=ARCHIVE_PAGE_SIZE,
                    query=query,
                    ordering=sort,
                    correspondent_id=correspondent,
                    document_type_id=document_type,
                    tag_ids=tag_wanted,
                    created_from=created_from,
                    created_to=created_to,
                )

            try:
                page_obj = await fetch(page)
            except httpx.HTTPStatusError as exc:
                # Paperless antwortet auf eine Seite hinter dem Ende mit 404 (z. B. nach
                # einem Filterwechsel im geteilten Link): dann die erste Seite zeigen.
                if page > 1 and exc.response.status_code == 404:
                    page_obj = await fetch(1)
                else:
                    raise
            docs = page_obj.documents
            # Von Paperless gelieferte, noch unbekannte IDs (z. B. ein eben angelegter Tag)
            # dürfen die Namensliste einmal neu laden – wie in den übrigen Listen.
            corr = await self._names(
                client, "correspondent", [d.correspondent_id for d in docs if d.correspondent_id]
            )
            types = await self._names(
                client, "document_type", [d.document_type_id for d in docs if d.document_type_id]
            )
            tags = await self._names(client, "tag", [t for d in docs for t in d.tag_ids])
            origin = self.repo.latest_document_ids_by_paperless([d.id for d in docs])
            rows = [
                ArchiveRow(
                    paperless_id=d.id,
                    title=d.title or f"#{d.id}",
                    correspondent=corr.get(d.correspondent_id) if d.correspondent_id else None,
                    document_type=types.get(d.document_type_id) if d.document_type_id else None,
                    tags=[tags.get(t, f"#{t}") for t in d.tag_ids],
                    document_date=_parse_paperless_date(d.created),
                    lector_document_id=origin.get(d.id),
                )
                for d in page_obj.documents
            ]

        def by_name(names: dict[int, str]) -> list[tuple[int, str]]:
            return sorted(names.items(), key=lambda item: (item[1].casefold(), item[0]))

        return ArchivePage(
            rows=rows,
            count=page_obj.count,
            page=page_obj.page,
            total_pages=page_obj.total_pages,
            correspondents=by_name(corr),
            document_types=by_name(types),
            tags=by_name(tags),
            correspondent=correspondent,
            document_type=document_type,
            tag_ids=tag_wanted,
            sort=sort,
        )

    async def set_recipient(self, paperless_id: int, label: str | None) -> bool:
        """Schreibt den Empfänger (oder leert ihn bei ``label=None``) ins Paperless-Feld.

        Liefert ``False``, wenn das select-Feld fehlt oder ein unbekanntes Label übergeben wurde.
        """
        if not self.recipient_enabled:
            return False
        async with self._paperless() as client:
            field = await self._recipient_field_cached(client)
            if field is None:
                return False
            value: object | None
            if label is None:
                value = None
            else:
                value = field.label_to_id.get(label)
                if value is None:
                    log.warning("Unbekanntes Empfänger-Label '%s' ignoriert", label)
                    return False
            async with self._recipient_write_lock:
                await client.set_custom_fields(paperless_id, {field.field_id: value})
                self.repo.mark_recipient_applied(paperless_id)
        return True


    # ---- Metadaten pflegen (Change metadaten-pflege) ----------------------

    @staticmethod
    def _form_of(
        doc: PaperlessDocument, corr: dict[int, str], types: dict[int, str]
    ) -> MetadataForm:
        return MetadataForm(
            title=doc.title or "",
            created=(doc.created or "")[:10],
            correspondent=(
                (corr.get(doc.correspondent_id) or f"#{doc.correspondent_id}")
                if doc.correspondent_id
                else ""
            ),
            document_type=(
                (types.get(doc.document_type_id) or f"#{doc.document_type_id}")
                if doc.document_type_id
                else ""
            ),
            tag_ids=list(doc.tag_ids),
            new_tags="",
            asn="" if doc.archive_serial_number is None else str(doc.archive_serial_number),
        )

    async def load_edit_view(self, paperless_id: int) -> EditView | None:
        """Liest das Dokument für das Bearbeiten-Formular. ``None``: unbekannt/keine Anbindung."""
        if not self.view_enabled:
            return None
        async with self._paperless() as client:
            try:
                doc = await client.get_document(paperless_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (403, 404):
                    return None
                raise
            corr, types, tags = await asyncio.gather(
                self._names(
                    client, "correspondent", [doc.correspondent_id] if doc.correspondent_id else []
                ),
                self._names(
                    client, "document_type", [doc.document_type_id] if doc.document_type_id else []
                ),
                self._names(client, "tag", doc.tag_ids),
            )
        view = await self.load_document_view(paperless_id)
        if view is None:
            return None
        form = self._form_of(doc, corr, types)
        return EditView(
            view=view,
            form=form,
            orig=MetadataForm(**{**form.__dict__, "tag_ids": list(form.tag_ids)}),
            modified=doc.modified,
            correspondents=sorted(corr.values(), key=str.casefold),
            document_types=sorted(types.values(), key=str.casefold),
            tags=sorted(tags.items(), key=lambda t: t[1].casefold()),
        )

    async def _edit_error(
        self,
        paperless_id: int,
        status: int,
        message: str,
        form: MetadataForm,
        orig: MetadataForm,
        modified: str | None,
        *,
        errors: dict[str, str] | None = None,
        new_names: list[str] | None = None,
        needs_confirm_new: bool = False,
    ) -> MetadataError:
        """Baut den Fehler samt Formular mit den Eingaben des Nutzers (Stand beim Öffnen)."""
        try:
            ev = await self.load_edit_view(paperless_id)
        except (httpx.HTTPError, PaperlessFieldError):
            ev = None
        if ev is not None:
            ev.form, ev.orig, ev.modified = form, orig, modified
            ev.errors = errors or {}
            ev.new_names = new_names or []
            ev.needs_confirm_new = needs_confirm_new
        return MetadataError(status, message, ev)

    @staticmethod
    def _validate_form(form: MetadataForm, orig: MetadataForm) -> dict[str, str]:
        errors: dict[str, str] = {}
        if not form.title.strip():
            errors["title"] = "Der Titel darf nicht leer sein."
        asn = form.asn.strip()
        if asn and not (asn.isascii() and asn.isdigit()):
            errors["asn"] = "Die Archivnummer muss eine ganze Zahl ab 0 sein."
        created = form.created.strip()
        if created:
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", created):
                    raise ValueError(created)
                date.fromisoformat(created)
            except ValueError:
                errors["created"] = "Bitte ein gültiges Datum angeben (JJJJ-MM-TT)."
        elif orig.created:
            errors["created"] = "Das Datum darf nicht leer sein."
        return errors

    @staticmethod
    def _changed_fields(form: MetadataForm, orig: MetadataForm) -> list[str]:
        changed: list[str] = []
        if form.title.strip() != orig.title.strip():
            changed.append("title")
        if form.created.strip() != orig.created.strip():
            changed.append("created")
        if _norm_name(form.correspondent) != _norm_name(orig.correspondent):
            changed.append("correspondent")
        if _norm_name(form.document_type) != _norm_name(orig.document_type):
            changed.append("document_type")
        if set(form.tag_ids) != set(orig.tag_ids) or _split_names(form.new_tags):
            changed.append("tags")
        if form.asn.strip() != orig.asn.strip():
            changed.append("asn")
        return changed

    @staticmethod
    def _conflicts(
        orig: MetadataForm, current: MetadataForm, tag_names: dict[int, str]
    ) -> dict[str, str]:
        """Felder, die in Paperless inzwischen anders stehen als beim Öffnen, samt Anzeigewert."""
        out: dict[str, str] = {}
        for name in ("title", "created", "correspondent", "document_type", "asn"):
            if _norm_name(getattr(orig, name)) != _norm_name(getattr(current, name)):
                out[name] = getattr(current, name) or "–"
        if set(orig.tag_ids) != set(current.tag_ids):
            out["tags"] = ", ".join(tag_names.get(t) or f"#{t}" for t in current.tag_ids) or "–"
        return out

    async def save_metadata(
        self,
        paperless_id: int,
        form: MetadataForm,
        orig: MetadataForm,
        modified: str | None,
        *,
        confirm_new: bool,
        user: str | None,
    ) -> None:
        """Schreibt die geänderten Kernfelder nach Paperless (Design D2-D4).

        Prüft die Eingabe, bildet den Diff gegen ``orig``, liest das Dokument neu und
        vergleicht ``modified`` (sonst 409), löst Namen auf, legt bestätigte neue Stammdaten
        an und sendet nur die geänderten Felder per PATCH. Fehler kommen als ``MetadataError``.
        """
        errors = self._validate_form(form, orig)
        if errors:
            raise await self._edit_error(
                paperless_id, 422, "Bitte die markierten Felder prüfen.", form, orig, modified,
                errors=errors,
            )  # fmt: skip
        changed = self._changed_fields(form, orig)
        if not changed:
            return
        try:
            patched = await self._save_metadata(
                paperless_id, form, orig, modified, changed, confirm_new=confirm_new
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403:
                raise await self._edit_error(
                    paperless_id, 403, _FORBIDDEN_MESSAGE, form, orig, modified
                ) from exc
            raise
        except PaperlessFieldError as exc:
            mapped: dict[str, str] = {}
            for key, msg in exc.errors.items():
                target = _PAPERLESS_FIELD_MAP.get(key)
                if target is None:
                    target, msg = "__all__", f"{key}: {msg}"
                mapped.setdefault(target, msg)
            raise await self._edit_error(
                paperless_id, 422, "Paperless hat die Eingabe abgelehnt.", form, orig, modified,
                errors=mapped,
            ) from exc  # fmt: skip
        log.info(
            "Metadaten geändert: paperless_id=%s felder=%s nutzer=%s",
            paperless_id,
            ",".join(changed),
            user or "anonym",
        )
        if patched:
            self.repo.notify_paperless(paperless_id)

    async def _resolve_name(self, client: PaperlessClient, kind: str, name: str) -> int | None:
        """Sucht ``name`` ohne Groß-/Kleinschreibung; bei Fehltreffer erst nach einem Neuladen."""
        found = _find_id(await self._names(client, kind), name)
        if found is None:
            self._name_cache.pop(kind, None)
            found = _find_id(await self._names(client, kind), name)
        return found

    async def _save_metadata(
        self,
        paperless_id: int,
        form: MetadataForm,
        orig: MetadataForm,
        modified: str | None,
        changed: list[str],
        *,
        confirm_new: bool,
    ) -> bool:
        """Schreibt die Änderung; ``True``, wenn ein PATCH an Paperless ging."""
        async with self._paperless() as client:
            doc = await client.get_document(paperless_id)
            if doc.modified != modified:
                corr, types, tags = await asyncio.gather(
                    self._names(client, "correspondent"),
                    self._names(client, "document_type"),
                    self._names(client, "tag", doc.tag_ids),
                )
                current = self._form_of(doc, corr, types)
                # Unveränderte Felder übernehmen den neuen Paperless-Stand; nur die Eingaben
                # des Nutzers bleiben stehen. Konflikt = vom Nutzer geändert UND in Paperless
                # inzwischen anders als beim Öffnen.
                merged = replace(form)
                if "title" not in changed:
                    merged.title = current.title
                if "created" not in changed:
                    merged.created = current.created
                if "correspondent" not in changed:
                    merged.correspondent = current.correspondent
                if "document_type" not in changed:
                    merged.document_type = current.document_type
                if "tags" not in changed:
                    merged.tag_ids = list(current.tag_ids)
                    merged.new_tags = ""
                if "asn" not in changed:
                    merged.asn = current.asn
                err = await self._edit_error(
                    paperless_id, 409,
                    "Das Dokument wurde in Paperless inzwischen geändert.",
                    merged, current, doc.modified,
                )  # fmt: skip
                if err.edit is not None:
                    err.edit.conflict = {
                        k: v
                        for k, v in self._conflicts(orig, current, tags).items()
                        if k in changed
                    }
                raise err

            if "asn" in changed and form.asn.strip():
                # Vor dem Anlegen neuer Stammdaten, sonst bleiben sie bei einer Dublette verwaist.
                if await client.asn_taken(int(form.asn.strip()), paperless_id):
                    raise await self._edit_error(
                        paperless_id, 422, "Bitte die markierten Felder prüfen.",
                        form, orig, modified,
                        errors={"asn": "Die Archivnummer ist bereits vergeben."},
                    )  # fmt: skip

            payload: dict[str, object] = {}
            new_names: list[tuple[str, str, str]] = []  # (Art, Name, Anzeige)
            corr_id = type_id = None
            if "correspondent" in changed and form.correspondent.strip():
                corr_id = await self._resolve_name(client, "correspondent", form.correspondent)
                if corr_id is None:
                    name = form.correspondent.strip()
                    new_names.append(("correspondent", name, f"Korrespondent: {name}"))
            if "document_type" in changed and form.document_type.strip():
                type_id = await self._resolve_name(client, "document_type", form.document_type)
                if type_id is None:
                    name = form.document_type.strip()
                    new_names.append(("document_type", name, f"Dokumenttyp: {name}"))
            tag_ids = list(dict.fromkeys(form.tag_ids))
            new_tag_names: list[str] = []
            if "tags" in changed:
                for name in _split_names(form.new_tags):
                    tid = await self._resolve_name(client, "tag", name)
                    if tid is None:
                        new_tag_names.append(name)
                        new_names.append(("tag", name, f"Tag: {name}"))
                    elif tid not in tag_ids:
                        tag_ids.append(tid)

            if new_names and not confirm_new:
                raise await self._edit_error(
                    paperless_id, 422,
                    "Neue Einträge müssen bestätigt werden.",
                    form, orig, modified,
                    new_names=[n[2] for n in new_names], needs_confirm_new=True,
                )  # fmt: skip

            for kind, name, _ in new_names:
                try:
                    if kind == "correspondent":
                        corr_id = await client.create_correspondent(name)
                    elif kind == "document_type":
                        type_id = await client.create_document_type(name)
                    else:
                        tag_ids.append(await client.create_tag(name))
                except PaperlessFieldError as exc:
                    shown = next(iter(exc.errors.values()), "")
                    target = "tags" if kind == "tag" else kind
                    raise await self._edit_error(
                        paperless_id, 422, "Paperless hat die Eingabe abgelehnt.",
                        form, orig, modified, errors={target: shown},
                    ) from exc  # fmt: skip
                self._name_cache.pop(kind, None)

            if "title" in changed:
                payload["title"] = form.title.strip()
            if "created" in changed:
                payload["created"] = form.created.strip()
            if "correspondent" in changed:
                payload["correspondent"] = corr_id if form.correspondent.strip() else None
            if "document_type" in changed:
                payload["document_type"] = type_id if form.document_type.strip() else None
            if "tags" in changed and set(tag_ids) != set(orig.tag_ids):
                payload["tags"] = tag_ids
            if "asn" in changed:
                payload["archive_serial_number"] = (
                    int(form.asn.strip()) if form.asn.strip() else None
                )
            if payload:
                await client.patch_document(paperless_id, payload)
            return bool(payload)

    async def add_note(self, paperless_id: int, text: str, user: str | None) -> None:
        """Hängt eine Notiz an das Dokument (Design D5)."""
        text = text.strip()
        if not text:
            raise MetadataError(422, "Die Notiz ist leer.")
        try:
            async with self._paperless() as client:
                await client.add_note(paperless_id, text)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403:
                raise MetadataError(403, _FORBIDDEN_MESSAGE) from exc
            raise
        log.info("Notiz hinzugefügt: paperless_id=%s nutzer=%s", paperless_id, user or "anonym")
        self.repo.notify_paperless(paperless_id)

    async def delete_note(self, paperless_id: int, note_id: int, user: str | None) -> None:
        """Löscht eine Notiz des Dokuments (Design D5)."""
        try:
            async with self._paperless() as client:
                await client.delete_note(paperless_id, note_id)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403:
                raise MetadataError(403, _FORBIDDEN_MESSAGE) from exc
            raise
        log.info(
            "Notiz gelöscht: paperless_id=%s notiz=%s nutzer=%s",
            paperless_id, note_id, user or "anonym",
        )  # fmt: skip
        self.repo.notify_paperless(paperless_id)

    async def load_delete_info(self, paperless_id: int) -> tuple[str, bool] | None:
        """Titel und Hinweis für die Löschrückfrage: hat Lector die Rechnung schon exportiert?"""
        if not self.view_enabled:
            return None
        async with self._paperless() as client:
            try:
                doc = await client.get_document(paperless_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (403, 404):
                    return None
                raise
        inv = self.repo.get_invoice_by_paperless(paperless_id)
        exported = inv is not None and (
            inv.sevdesk_status == SevdeskStatus.EXPORTED or bool(inv.sevdesk_voucher_id)
        )
        return doc.title or f"#{doc.id}", exported

    async def delete_document(self, paperless_id: int, user: str | None) -> str:
        """Verschiebt das Dokument in den Paperless-Papierkorb (Design D6); liefert den Titel.

        Lectors eigene Daten räumt erst der erfolgreiche DELETE ab; bei einem Fehler bleibt
        alles stehen und die Ausnahme läuft durch.
        """
        title = f"#{paperless_id}"
        try:
            async with self._paperless() as client:
                doc = await client.get_document(paperless_id)
                title = doc.title or title
                await client.delete_document(paperless_id)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code == 403:
                raise MetadataError(403, _FORBIDDEN_MESSAGE) from exc
            if code != 404:
                raise
            # Schon weg (z. B. in Paperless gelöscht): wie gelöscht behandeln, Bezüge aufräumen.
        self.repo.forget_paperless_document(paperless_id)
        log.info("Dokument gelöscht: paperless_id=%s nutzer=%s", paperless_id, user or "anonym")
        self.repo.notify_paperless(paperless_id)
        return title

    async def suggest_recipient(self, paperless_id: int) -> RecipientSuggestion | None:
        """KI-Vorschlag für ein einzelnes Dokument; wendet ihn ggf. automatisch an."""
        if not self.recipient_llm_enabled:
            return None
        async with self._paperless() as client:
            field = await self._recipient_field_cached(client)
            if field is None or not field.labels:
                return None
            doc = await client.get_document(paperless_id)
            # Bewusst OHNE Karte: Dies ist der Einzelvorschlag für genau EIN Dokument — die
            # vollständige Korrespondenten-Karte zu holen wäre hier teurer als der direkte
            # Einzelabruf, den _correspondent_name ohne übergebene Karte ohnehin nutzt.
            correspondent = await self._correspondent_name(client, doc)
            async with self._suggester() as suggester:
                return await self._suggest_for_doc(client, suggester, field, doc, correspondent)

    def start_batch(self, limit: int | None = None) -> None:
        """Startet den Batch-Lauf im Hintergrund und hält eine Task-Referenz.

        Ohne gehaltene Referenz könnte der Event-Loop den Task verwerfen, da er nur
        schwache Referenzen auf Tasks hält.
        """
        # _batch_task deckt auch das Fenster ab, in dem der Task erstellt, aber noch nicht
        # gelaufen ist (dort ist _progress.running noch False) — verhindert doppelte Läufe.
        if (
            not self.recipient_llm_enabled
            or self._progress.running
            or self._batch_task is not None
        ):
            return
        self._batch_task = asyncio.create_task(self.suggest_recipients_batch(limit))
        self._batch_task.add_done_callback(lambda _: setattr(self, "_batch_task", None))

    async def suggest_recipients_batch(self, limit: int | None = None) -> int:
        """Schlägt für bis zu ``limit`` Dokumente ohne Empfänger einen vor (Hintergrund-Lauf).

        ``None`` bedeutet die in den Einstellungen hinterlegte Obergrenze. Liefert die
        Anzahl verarbeiteter Dokumente. Bereits mit Vorschlag/Empfänger versehene
        Dokumente werden übersprungen, sodass der Lauf gefahrlos wiederholbar ist.
        """
        if not self.recipient_llm_enabled or self._progress.running:
            return 0
        maximum = self.settings.recipient_batch_max
        effective = maximum if limit is None else min(limit, maximum)
        self._batch_stop = False
        self._progress = BatchProgress(running=True)
        streak = 0
        last_publish = 0.0
        # Nur die jenseits des Limits gefundenen Dokumente (aus _collect_missing_ids) —
        # bleibt der Lauf durch Stopp/Fehlerserie/Ausnahme vor dem Ende der Liste stehen,
        # zählt das ``finally`` unten die eingeplanten, aber nicht mehr erreichten
        # Dokumente hinzu. Vorbelegt, falls die Ausnahme schon vor der Zuweisung greift.
        rest = 0

        def publish(force: bool = False) -> None:
            nonlocal last_publish
            now = time.monotonic()
            if force or now - last_publish >= BATCH_PUBLISH_INTERVAL:
                last_publish = now
                self.repo.notify_batch()

        try:
            async with self._paperless() as client:
                field = await self._recipient_field_cached(client)
                if field is None or not field.labels:
                    self._progress.aborted_reason = (
                        "Empfänger-Feld ist in Paperless nicht vorhanden oder hat keine "
                        "Auswahloptionen — Lauf beendet, ohne ein Dokument zu bearbeiten."
                    )
                    return 0
                doc_ids, rest = await self._collect_missing_ids(client, field, effective)
                self._progress.total = len(doc_ids)
                self._progress.remaining = rest
                publish(force=True)
                # Korrespondenten-Karte einmal für DIESEN Batch-Lauf holen (eigener Lauf,
                # unabhängig vom periodischen Sync — siehe sync_once). Nur bei tatsächlich
                # anstehenden Dokumenten abrufen, damit ein leerer Lauf keine unnötige
                # Anfrage auslöst.
                corr_map = await client.correspondent_map() if doc_ids else {}
                async with self._suggester() as suggester:
                    for doc_id in doc_ids:
                        if self._batch_stop:
                            self._progress.stopped = True
                            break
                        # Erneut prüfen: Der Lauf kann lange dauern; in der Zwischenzeit kann
                        # ein Dokument per UI bearbeitet worden sein (manueller Empfänger /
                        # Einzelvorschlag). Dann nicht erneut verarbeiten/überschreiben — zählt
                        # aber sichtbar als "übersprungen", nicht stillschweigend gar nicht.
                        cache = self.repo.get_recipient_cache(doc_id)
                        if _recipient_cache_complete(cache):
                            self._progress.skipped += 1
                        else:
                            try:
                                doc = await client.get_document(doc_id)
                                correspondent = await self._correspondent_name(
                                    client, doc, corr_map
                                )
                                await self._suggest_for_doc(
                                    client, suggester, field, doc, correspondent,
                                    guard_concurrent=True,
                                )
                                self._progress.done += 1
                                streak = 0
                            except Exception:
                                log.exception(
                                    "Empfänger-Vorschlag für Dokument %s fehlgeschlagen", doc_id
                                )
                                self._progress.failed += 1
                                streak += 1
                                if streak >= BATCH_ERROR_STREAK:
                                    self._progress.aborted_reason = (
                                        f"{streak} Fehler in Folge — Lauf abgebrochen. "
                                        "Bitte Log und API-Zugang prüfen."
                                    )
                                    publish()
                                    break
                        # Auch beim Überspringen melden — sonst bleibt der Fortschrittsbalken
                        # bei vielen Übersprüngen in Folge minutenlang stehen, weil publish()
                        # sonst nur bei done/failed erreicht würde.
                        publish()
        except Exception as exc:
            # Ausnahme VOR/ZWISCHEN der Dokumentschleife (z.B. Paperless während des
            # Batch-Starts neu gestartet) darf den Lauf nicht wortlos mit "0 verarbeitet"
            # enden lassen — sonst zeigt die Oberfläche einen unauffälligen Erfolg vor.
            log.exception("Empfänger-Batch vor/während der Verarbeitung abgebrochen")
            self._progress.aborted_reason = (
                f"Lauf abgebrochen — unerwarteter Fehler: {exc}"
            )
        finally:
            self._progress.running = False
            # Eingeplante, aber wegen Stopp/Fehlerserie/Ausnahme nicht mehr erreichte
            # Dokumente zählen zum offenen Rest dazu — sonst zeigt "offen" nur den
            # Limit-Rest und unterschlägt einen abgebrochenen Lauf fast vollständig.
            processed = self._progress.done + self._progress.failed + self._progress.skipped
            unprocessed = max(0, self._progress.total - processed)
            self._progress.remaining = rest + unprocessed
            self._progress.finished_at = datetime.now(UTC)
            publish(force=True)
        log.info(
            "Empfänger-Batch beendet: %s verarbeitet, %s übersprungen, %s Fehler, %s offen",
            self._progress.done, self._progress.skipped, self._progress.failed,
            self._progress.remaining,
        )
        return self._progress.done

    async def _collect_missing_ids(
        self, client: PaperlessClient, field: SelectField, limit: int
    ) -> tuple[list[int], int]:
        """Sammelt bis zu ``limit`` IDs von Dokumenten ohne Empfänger und ohne Vorschlag.

        Liefert zusätzlich den Rest: wie viele passende Dokumente wegen des Limits
        **nicht** eingeplant wurden. Vollständig gecachte Dokumente (Status != ``none``
        UND ``it_probability`` vorhanden) werden übersprungen, damit ein wiederholter Lauf
        tatsächlich neue Dokumente erreicht und nicht an den ersten hängen bleibt. Alte
        Einträge ohne IT-Consulting-Einschätzung werden dagegen nachgeholt.
        """
        ids: list[int] = []
        rest = 0
        page = 1
        while True:
            page_obj = await client.search_documents(
                page=page, page_size=RECIPIENT_PAGE_SIZE, missing_field_id=field.field_id
            )
            if not page_obj.documents:
                break
            page_ids = [d.id for d in page_obj.documents]
            caches = self.repo.get_recipient_caches(page_ids)
            for doc_id in page_ids:
                if _recipient_cache_complete(caches.get(doc_id)):
                    continue
                if len(ids) < limit:
                    ids.append(doc_id)
                else:
                    rest += 1
            if page >= page_obj.total_pages:
                break
            page += 1
        return ids, rest

    async def _suggest_for_doc(
        self,
        client: PaperlessClient,
        suggester: RecipientSuggester,
        field: SelectField,
        doc: PaperlessDocument,
        correspondent: str | None,
        *,
        guard_concurrent: bool = False,
    ) -> RecipientSuggestion:
        suggestion = await suggester.suggest(
            title=doc.title,
            correspondent=correspondent,
            content=doc.content,
            options=field.labels,
        )
        s = self.settings
        auto = (
            s.recipient_llm_auto_apply
            and suggestion.label is not None
            and suggestion.confidence >= s.recipient_llm_min_confidence
        )
        # Check + Write atomar unter dem Write-Lock: Der LLM-Call oben dauert; in dieser Zeit
        # kann das Dokument einen Empfänger bekommen haben. Der Lock serialisiert gegen
        # set_recipient, sodass der Re-Check unmittelbar vor dem Write greift. Maßgeblich ist
        # das Paperless-Feld SELBST (nicht nur Lectors Cache): Es kann auch direkt in Paperless
        # gesetzt worden sein. Daher live gegenprüfen und einen vorhandenen Empfänger nicht
        # überschreiben. Beim nutzerinitiierten Einzel-Vorschlag ist Überschreiben gewollt
        # (guard_concurrent=False).
        async with self._recipient_write_lock:
            if guard_concurrent:
                fresh = await client.get_document(doc.id)
                if client.select_value(fresh, field.field_id):
                    return suggestion
                if _recipient_cache_complete(self.repo.get_recipient_cache(doc.id)):
                    return suggestion
            # Im Batch-Lauf (guard_concurrent=True) löst JEDES Dokument sonst zusätzlich zum
            # gedrosselten "batch:recipient"-Ereignis ein eigenes ungedrosseltes "rec:<id>"
            # aus — 1500 Dokumente erzeugen dann 1500 SSE-Ereignisse, die die Drossel gerade
            # verhindern soll. Der Einzel-Vorschlag (guard_concurrent=False) meldet weiterhin
            # sofort, weil dort kein Batch-Ereignis nachzieht.
            notify = not guard_concurrent
            if auto:
                option_id = field.label_to_id.get(suggestion.label or "")
                if option_id:
                    await client.set_custom_fields(doc.id, {field.field_id: option_id})
                    self.repo.mark_recipient_applied(doc.id, notify=notify)
                    return suggestion
            status = RecipientStatus.SUGGESTED if suggestion.label else RecipientStatus.UNKNOWN
            self.repo.set_recipient_cache(
                doc.id,
                suggested_label=suggestion.label,
                confidence=suggestion.confidence,
                reasoning=suggestion.reasoning,
                status=status,
                it_probability=suggestion.it_probability,
                notify=notify,
            )
        return suggestion

    # ---- Rückschrieb-Helfer ---------------------------------------------

    async def _write_back_giro(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        paperless_id: int,
        pdata: PaymentData,
    ) -> None:
        values: dict[int, object] = {}
        if ids.get("cf_giro_iban") is not None and pdata.iban:
            values[ids["cf_giro_iban"]] = pdata.iban  # type: ignore[index]
        if ids.get("cf_giro_amount") is not None and pdata.amount is not None:
            values[ids["cf_giro_amount"]] = f"{pdata.amount:.2f} {pdata.currency}"  # type: ignore[index]
        if values:
            await client.set_custom_fields(paperless_id, values)

    async def _write_back_export(
        self, invoice_id: int, paperless_id: int, voucher_id: str, link: str | None
    ) -> None:
        async with self._paperless() as client:
            ids = await self._resolve(client)
            await self._apply_export_write_back(
                client, ids, invoice_id, paperless_id, voucher_id, link
            )

    async def _apply_export_write_back(
        self,
        client: PaperlessClient,
        ids: dict[str, int | None],
        invoice_id: int,
        paperless_id: int,
        voucher_id: str,
        link: str | None,
        *,
        retry: bool = False,
    ) -> None:
        """Rückschrieb eines Exports, idempotent (auch für das Nachholen im Sync).

        Felder setzen und Tag hinzufügen sind wiederholbar; die Notiz entsteht nur, wenn
        noch keine Notiz „Nach SevDesk exportiert — Beleg <id>“ existiert. Der Empfänger geht
        auf die Kontext-Option; fehlt sie im Feld, werden die übrigen Felder trotzdem
        geschrieben und der Hinweis als Ereignis vermerkt.

        Beim Erstexport (``retry=False``) wird der Empfänger gesetzt — dort hat der Nutzer
        bestätigt. Im Nachholpfad (``retry=True``) liegt der Export womöglich Stunden zurück:
        das Dokument wird live gelesen und der Empfänger nur gesetzt, wenn das Feld leer ist
        oder schon der Kontext-Option entspricht. Ein anderer, inzwischen gesetzter Empfänger
        wird NICHT überschrieben (Ereignis „Hinweis“, einmalig).
        """
        values: dict[int, object] = {}
        if ids.get("cf_sevdesk_id") is not None:
            values[ids["cf_sevdesk_id"]] = voucher_id  # type: ignore[index]
        if ids.get("cf_exported_at") is not None:
            values[ids["cf_exported_at"]] = datetime.now(UTC).strftime("%Y-%m-%d")  # type: ignore[index]
        label = self.settings.sevdesk_context_label
        field = await self._recipient_field_cached(client)
        option_id = None
        if field is not None:
            option_id = next(
                (oid for lbl, oid in field.label_to_id.items() if same_label(lbl, label)), None
            )
        set_recipient = option_id is not None
        if option_id is not None and field is not None and retry:
            doc = await client.get_document(paperless_id)
            current = client.select_value(doc, field.field_id)
            if current is not None and current != option_id:
                set_recipient = False
                other = field.id_to_label.get(current, current)
                hint = (
                    f"Empfänger nicht überschrieben: am Dokument steht inzwischen „{other}“ "
                    f"(nicht „{label}“)"
                )
                log.warning("Rückschrieb Rechnung %s: %s", invoice_id, hint)
                self._add_event_once(
                    invoice_id, InvoiceEventType.WRITTEN_BACK, f"Hinweis: {hint}"
                )
        if option_id is None:
            hint = (
                f"Empfänger nicht gesetzt: Option „{label}“ fehlt im Feld "
                f"„{self.settings.cf_recipient}“ bzw. das Feld ist nicht vorhanden"
            )
            log.warning("Rückschrieb Rechnung %s: %s", invoice_id, hint)
            self._add_event_once(invoice_id, InvoiceEventType.WRITTEN_BACK, f"Hinweis: {hint}")
        elif set_recipient and field is not None:
            values[field.field_id] = option_id
        if values:
            await client.set_custom_fields(paperless_id, values)
        if set_recipient and option_id is not None:
            # Erst nach erfolgreichem Schreiben: sonst stünde lokal ein Empfänger, den
            # Paperless nicht kennt (der nächste Sync würde ihn ohnehin zurücksetzen).
            self.repo.update_invoice(invoice_id, recipient_label=label)
        if ids.get("tag_sevdesk_done") is not None:
            await client.add_tags(paperless_id, [ids["tag_sevdesk_done"]])  # type: ignore[list-item]
        prefix = f"Nach SevDesk exportiert — Beleg {voucher_id}"
        existing = await client.get_notes(paperless_id)
        # Wortgrenze: Beleg „12“ darf nicht durch eine Notiz zu Beleg „123“ als vorhanden gelten.
        pattern = re.compile(re.escape(prefix) + r"(?!\w)")
        if not any(pattern.search(n) for n in existing):
            note = prefix
            if link:
                note += f" ({link})"
            await client.add_note(paperless_id, note)

    async def _retry_write_backs(
        self, client: PaperlessClient, ids: dict[str, int | None]
    ) -> None:
        """Holt Rückschriebe nach, die beim Export scheiterten (``written_back_at`` leer)."""
        for inv in self.repo.list_invoices(
            sevdesk_status=SevdeskStatus.EXPORTED, limit=_ALL_INVOICES
        ):
            if inv.written_back_at is not None or not inv.sevdesk_voucher_id:
                continue
            try:
                await self._apply_export_write_back(
                    client, ids, inv.id, inv.paperless_id, inv.sevdesk_voucher_id, None,
                    retry=True,
                )  # fmt: skip
                self.repo.mark_written_back(inv.id)
                self.repo.add_invoice_event(
                    inv.id, InvoiceEventType.WRITTEN_BACK, "Rückschrieb nachgeholt"
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    log.exception(
                        "Nachholen des Rückschriebs für Rechnung %s fehlgeschlagen", inv.id
                    )
                    self._add_event_once(
                        inv.id, InvoiceEventType.WRITE_BACK_FAILED, _write_back_error(exc)
                    )
                    continue
                # Dokument in Paperless gelöscht: es gibt nichts mehr zurückzuschreiben und
                # ein erneuter Versuch würde jeden Lauf wieder mit 404 scheitern. Deshalb
                # als erledigt markieren (written_back_at) und einmalig vermerken.
                log.warning(
                    "Rückschrieb Rechnung %s: Dokument %s in Paperless nicht mehr vorhanden",
                    inv.id,
                    inv.paperless_id,
                )
                self.repo.mark_written_back(inv.id)
                self._add_event_once(
                    inv.id,
                    InvoiceEventType.WRITTEN_BACK,
                    "Hinweis: Dokument in Paperless nicht mehr vorhanden — "
                    "Rückschrieb entfällt",
                )
            except Exception as exc:
                log.exception("Nachholen des Rückschriebs für Rechnung %s fehlgeschlagen", inv.id)
                self._add_event_once(
                    inv.id, InvoiceEventType.WRITE_BACK_FAILED, _write_back_error(exc)
                )
