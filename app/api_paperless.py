"""App-Schnittstelle: Paperless-Endpunkte (Change app-schnittstelle-alltag, design.md D1, D4).

Archiv, Stammdaten, Dokumentansicht, Datei-Auslieferung, Metadaten-Pflege, Notizen und
Empfänger unter `/api/v1`. Nutzt `ApiError`, die Bereichs-Abhängigkeiten (`require_archive` …)
und die Ausgabemodelle aus `api.py`; `main` wird nicht importiert (Dateihilfen liegen in
`dateiauslieferung`). Eingehängt in `main` wie `api.router`.

Die Fachlogik bleibt in `PaperlessSync` (dieselbe wie im Web); die Routen übersetzen nur
Anfrage und Antwort. Datumswerte gehen als `YYYY-MM-DD`, Zeitpunkte als UTC mit `Z` hinaus.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .api import (
    MAX_ID,
    ApiError,
    UtcTime,
    require_archive,
    require_recipient_suggestions,
    require_recipients,
)
from .dateiauslieferung import (
    _ORIGINAL_DOWNLOAD_TYPES,
    _ORIGINAL_PREVIEW_TYPES,
    _PREVIEW_HEADERS,
    _PREVIEW_TYPE_RE,
    _attachment_disposition,
    _locate_original_sync,
)
from .paperless_sync import (
    ARCHIVE_SORTS,
    EditView,
    MetadataError,
    MetadataForm,
    PaperlessSync,
)

router = APIRouter()

# Dateiendung je ausgelieferter Vorschau (nur für den vorgeschlagenen Dateinamen).
_PREVIEW_EXTENSIONS = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/tiff": "tif",
}


# ---- Ausgabemodelle ---------------------------------------------------------------------


class NameOut(BaseModel):
    id: int
    name: str


class ArchiveRowOut(BaseModel):
    paperless_id: int
    title: str
    correspondent: str | None
    document_type: str | None
    tags: list[str]
    document_date: str | None
    lector_document_id: int | None


class ArchiveFiltersOut(BaseModel):
    """Die wirksamen Filter; unbekannte Werte sind schon verworfen (`null` bzw. leer)."""

    q: str | None
    correspondent: int | None
    document_type: int | None
    tag_ids: list[int]
    created_from: str | None = Field(serialization_alias="from")
    created_to: str | None = Field(serialization_alias="to")
    sort: str


class ArchiveOut(BaseModel):
    rows: list[ArchiveRowOut]
    count: int
    page: int
    total_pages: int
    filters: ArchiveFiltersOut


class MasterdataOut(BaseModel):
    correspondents: list[NameOut]
    document_types: list[NameOut]
    tags: list[NameOut]


class CustomFieldOut(BaseModel):
    name: str
    value: str


class NoteOut(BaseModel):
    id: int | None
    text: str
    author: str | None
    created: UtcTime | None


class MetadataOut(BaseModel):
    """Bearbeitbarer Stand der Kernfelder; Grundlage für `orig` beim Speichern."""

    title: str
    created: str | None
    correspondent: str | None
    document_type: str | None
    tag_ids: list[int]
    asn: int | None


class RecipientStateOut(BaseModel):
    field_present: bool
    options: list[str]
    current: str | None


class PaperlessDocumentOut(BaseModel):
    paperless_id: int
    title: str
    correspondent: str | None
    document_type: str | None
    created: str | None
    added: str | None
    archive_serial_number: int | None
    page_count: int | None
    tags: list[str]
    custom_fields: list[CustomFieldOut]
    notes: list[NoteOut]
    # Änderungszeitpunkt aus Paperless: Grundlage des Konfliktschutzes beim Speichern.
    modified: str | None
    metadata: MetadataOut
    recipient: RecipientStateOut
    invoice_id: int | None
    lector_document_id: int | None


class RecipientSuggestionOut(BaseModel):
    label: str | None
    confidence: float
    reasoning: str | None
    it_probability: float | None


class RecipientSuggestionResultOut(BaseModel):
    suggestion: RecipientSuggestionOut | None


class RecipientSetOut(BaseModel):
    paperless_id: int
    recipient: str | None


class RecipientCacheOut(BaseModel):
    label: str | None
    confidence: float | None
    reasoning: str | None
    status: str


class RecipientRowOut(BaseModel):
    paperless_id: int
    title: str
    correspondent: str | None
    document_date: str | None
    current_recipient: str | None
    suggestion: RecipientCacheOut | None


class RecipientListOut(BaseModel):
    rows: list[RecipientRowOut]
    options: list[str]
    field_present: bool
    count: int
    page: int
    total_pages: int


# ---- Eingabemodelle ---------------------------------------------------------------------


class MetadataIn(BaseModel):
    """Felder von `MetadataForm`. In `orig` müssen alle Kernfelder genannt sein (`title`,
    `created`, `correspondent`, `document_type`, `tag_ids`, `asn`; `new_tags` darf fehlen),
    sonst 422 `invalid_request`; in `changes` gilt ein fehlendes Feld als unverändert, `null`
    leert das Feld."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    created: str | None = None
    correspondent: str | None = None
    document_type: str | None = None
    tag_ids: list[int] | None = None
    # Neue Tags als Liste von Namen (werden nur mit `confirm_new` angelegt).
    new_tags: list[str] | None = None
    asn: int | None = None


# Pflichtfelder von `orig` beim Speichern (`new_tags` darf fehlen).
_ORIG_REQUIRED = ("title", "created", "correspondent", "document_type", "tag_ids", "asn")


class MetadataPatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    modified: str | None = None
    orig: MetadataIn
    changes: MetadataIn = Field(default_factory=MetadataIn)
    confirm_new: bool = False


class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


class RecipientIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient: str | None = None


# ---- Hilfen -----------------------------------------------------------------------------


def _not_found(message: str = "Dokument nicht gefunden.") -> ApiError:
    return ApiError(404, "not_found", message)


def _paperless_id(paperless_id: int) -> int:
    """Eine Kennung außerhalb von 1..2**63-1 gibt es nie: 404 ohne Aufruf bei Paperless."""
    if not 1 <= paperless_id <= MAX_ID:
        raise _not_found()
    return paperless_id


def _sync(request: Request) -> PaperlessSync:
    return request.app.state.sync


def _acting_user(request: Request) -> str | None:
    """Angemeldeter Nutzer für das Anwendungslog; ohne Anmeldung ``None``."""
    session = request.scope.get("session") or {}
    return session.get("user") or None


@contextmanager
def _unknown_is_404() -> Iterator[None]:
    """Paperless meldet 404 für ein unbekanntes Dokument: als `not_found` der Schnittstelle.
    Andere Paperless-Fehler laufen zum zentralen Handler (502 `paperless_unavailable`)."""
    try:
        yield
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise _not_found() from exc
        raise


def _int_or_none(raw: str | None) -> int | None:
    """Ganze Zahl >= 1 aus einem Adressparameter; alles andere gilt als nicht gesetzt."""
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


def _day(value: datetime | None) -> str | None:
    return value.date().isoformat() if value is not None else None


def _parse_time(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _names(pairs: list[tuple[int, str]]) -> list[NameOut]:
    return [NameOut(id=i, name=n) for i, n in pairs]


def _metadata_out(form: MetadataForm) -> MetadataOut:
    asn = form.asn.strip()
    return MetadataOut(
        title=form.title,
        created=form.created or None,
        correspondent=form.correspondent or None,
        document_type=form.document_type or None,
        tag_ids=list(form.tag_ids),
        asn=int(asn) if asn.isascii() and asn.isdigit() else None,
    )


def _document_out(sync: PaperlessSync, ev: EditView) -> PaperlessDocumentOut:
    """Dokumentansicht aus dem Bearbeiten-Stand. `ev.orig` und `ev.modified` sind der Stand
    in Paperless (bei einem Konflikt der aktuelle, nicht der des Clients)."""
    view = ev.view
    return PaperlessDocumentOut(
        paperless_id=view.paperless_id,
        title=view.title,
        correspondent=view.correspondent,
        document_type=view.document_type,
        created=_day(view.created),
        added=_day(view.added),
        archive_serial_number=view.archive_serial_number,
        page_count=view.page_count,
        tags=list(view.tags),
        custom_fields=[CustomFieldOut(name=f.name, value=f.value) for f in view.custom_fields],
        notes=[
            NoteOut(id=n.id, text=n.text, author=n.author, created=_parse_time(n.created))
            for n in view.notes
        ],
        modified=ev.modified,
        metadata=_metadata_out(ev.orig),
        recipient=RecipientStateOut(
            field_present=view.recipient_field_present,
            options=list(view.recipient_options),
            current=view.current_recipient,
        ),
        invoice_id=view.invoice.id if view.invoice is not None else None,
        lector_document_id=sync.repo.latest_document_ids_by_paperless([view.paperless_id]).get(
            view.paperless_id
        ),
    )


async def _load_document(request: Request, paperless_id: int) -> PaperlessDocumentOut:
    sync = _sync(request)
    ev = await sync.load_edit_view(paperless_id)
    if ev is None:
        raise _not_found()
    return _document_out(sync, ev)


def _form_of(values: MetadataIn, *, base: MetadataForm | None = None) -> MetadataForm:
    """Baut ein `MetadataForm`. Mit `base` bleiben nicht genannte Felder auf dessen Wert
    (`changes`), ohne `base` gelten sie als leer (`orig`)."""
    form = MetadataForm(**base.__dict__) if base is not None else MetadataForm()
    if base is not None:
        form.tag_ids = list(base.tag_ids)
    given = values.model_fields_set
    if "title" in given:
        form.title = (values.title or "").strip()
    if "created" in given:
        form.created = (values.created or "").strip()
    if "correspondent" in given:
        form.correspondent = (values.correspondent or "").strip()
    if "document_type" in given:
        form.document_type = (values.document_type or "").strip()
    if "tag_ids" in given:
        form.tag_ids = list(values.tag_ids or [])
    if "new_tags" in given:
        form.new_tags = ", ".join(n.strip() for n in values.new_tags or [] if n.strip())
    if "asn" in given:
        form.asn = "" if values.asn is None else str(values.asn)
    return form


def _metadata_api_error(
    exc: MetadataError, sync: PaperlessSync, submitted: MetadataForm | None, plain_field: str
) -> ApiError:
    """Übersetzt `MetadataError` in die Fehlerantwort der Schnittstelle (D5)."""
    ev = exc.edit
    if exc.status == 403:
        return ApiError(403, "paperless_forbidden", exc.message)
    if exc.status == 409:
        current = _document_out(sync, ev).model_dump(mode="json") if ev is not None else None
        shown = ev.form if ev is not None else submitted
        return ApiError(
            409,
            "conflict",
            exc.message,
            {
                "current": current,
                "conflict": dict(ev.conflict) if ev is not None else {},
                "form": _metadata_out(shown).model_dump(mode="json") if shown else None,
            },
        )
    if exc.status == 422 and ev is not None and ev.needs_confirm_new:
        return ApiError(422, "needs_confirmation", exc.message, {"new_names": list(ev.new_names)})
    if exc.status == 422:
        fields = dict(ev.errors) if ev is not None and ev.errors else {plain_field: exc.message}
        return ApiError(422, "invalid", exc.message, {"fields": fields})
    return ApiError(exc.status, "invalid", exc.message)


def _inline_disposition(filename: str) -> str:
    """``Content-Disposition: inline`` mit ASCII-Rückfall und RFC-5987-Name (UTF-8)."""
    return "inline" + _attachment_disposition(filename)[len("attachment") :]


# ---- Archiv und Stammdaten (2.1) --------------------------------------------------------


@router.get("/api/v1/archive", response_model=ArchiveOut, dependencies=[Depends(require_archive)])
async def archive(
    request: Request,
    q: str | None = Query(None),
    correspondent: str | None = Query(None),
    document_type: str | None = Query(None),
    tag: Annotated[list[str] | None, Query()] = None,
    created_from: str | None = Query(None, alias="from"),
    created_to: str | None = Query(None, alias="to"),
    sort: str | None = Query(None),
    page: str | None = Query(None),
) -> ArchiveOut:
    """Archiv wie im Web; ungültige oder unbekannte Filterwerte gelten als nicht gesetzt."""
    search = (q or "").strip() or None
    result = await _sync(request).list_archive(
        page=_int_or_none(page) or 1,
        query=search,
        correspondent=_int_or_none(correspondent),
        document_type=_int_or_none(document_type),
        tag_ids=[t for t in map(_int_or_none, tag or []) if t is not None],
        created_from=_iso_date_or_none(created_from),
        created_to=_iso_date_or_none(created_to),
        sort=sort or ARCHIVE_SORTS[0],
    )
    return ArchiveOut(
        rows=[
            ArchiveRowOut(
                paperless_id=r.paperless_id,
                title=r.title,
                correspondent=r.correspondent,
                document_type=r.document_type,
                tags=list(r.tags),
                document_date=_day(r.document_date),
                lector_document_id=r.lector_document_id,
            )
            for r in result.rows
        ],
        count=result.count,
        page=result.page,
        total_pages=result.total_pages,
        filters=ArchiveFiltersOut(
            q=search,
            correspondent=result.correspondent,
            document_type=result.document_type,
            tag_ids=list(result.tag_ids),
            created_from=_iso_date_or_none(created_from),
            created_to=_iso_date_or_none(created_to),
            sort=result.sort,
        ),
    )


@router.get(
    "/api/v1/masterdata", response_model=MasterdataOut, dependencies=[Depends(require_archive)]
)
async def masterdata(request: Request) -> MasterdataOut:
    """Korrespondenten, Dokumenttypen und Tags (aus dem Zwischenspeicher der Namenslisten)."""
    data = await _sync(request).master_data()
    return MasterdataOut(
        correspondents=_names(data["correspondents"]),
        document_types=_names(data["document_types"]),
        tags=_names(data["tags"]),
    )


# ---- Dokumentansicht und Dateien (2.2) --------------------------------------------------


@router.get(
    "/api/v1/paperless/{paperless_id}",
    response_model=PaperlessDocumentOut,
    dependencies=[Depends(require_archive)],
)
async def paperless_document(request: Request, paperless_id: int) -> PaperlessDocumentOut:
    return await _load_document(request, _paperless_id(paperless_id))


@router.get("/api/v1/paperless/{paperless_id}/file", dependencies=[Depends(require_archive)])
async def paperless_file(request: Request, paperless_id: int) -> Response:
    """Vorschau (PDF oder Bild) über Lectors Zugang; andere Typen werden nie ausgeliefert."""
    _paperless_id(paperless_id)
    result = await _sync(request).fetch_document_preview(paperless_id)
    if result is None:
        raise _not_found()
    content, content_type = result
    media_type = content_type.split(";", 1)[0].strip().lower()
    # Nur Dokumenttypen durchlassen: ein text/html-Körper liefe sonst auf Lectors Origin.
    if not _PREVIEW_TYPE_RE.fullmatch(media_type):
        raise ApiError(415, "unsupported_type", "Dieser Dateityp wird nicht ausgeliefert.")
    name = f"dokument-{paperless_id}.{_PREVIEW_EXTENSIONS[media_type]}"
    headers = {
        **_PREVIEW_HEADERS,
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": _inline_disposition(name),
    }
    return Response(content, media_type=content_type, headers=headers)


@router.get("/api/v1/documents/{document_id}/original")
async def document_original(request: Request, document_id: int) -> Response:
    """Lokales Original eines Vorgangs (nur aus `processed`/`error`, Pfad aus der Datenbank).
    PDF und Bilder inline, XML-E-Rechnungen als Download."""
    if not 1 <= document_id <= MAX_ID:
        raise ApiError(404, "not_found", "Vorgang nicht gefunden.")
    repo = request.app.state.repo
    doc = repo.get_document(document_id)
    if doc is None:
        raise ApiError(404, "not_found", "Vorgang nicht gefunden.")
    path = await asyncio.to_thread(_locate_original_sync, repo, request.app.state.settings, doc)
    if path is None:
        raise ApiError(404, "original_missing", "Das Original ist nicht mehr vorhanden.")
    suffix = path.suffix.lower()
    preview_type = _ORIGINAL_PREVIEW_TYPES.get(suffix)
    if preview_type is not None:
        return FileResponse(
            path,
            media_type=preview_type,
            headers={
                **_PREVIEW_HEADERS,
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": _inline_disposition(doc.original_filename),
            },
        )
    return FileResponse(
        path,
        media_type=_ORIGINAL_DOWNLOAD_TYPES.get(suffix, "application/octet-stream"),
        headers={
            "Content-Disposition": _attachment_disposition(doc.original_filename),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ---- Pflege: Metadaten, Notizen, Löschen (2.3, 2.4) -------------------------------------


@router.patch(
    "/api/v1/paperless/{paperless_id}",
    response_model=PaperlessDocumentOut,
    dependencies=[Depends(require_archive)],
)
async def paperless_patch(
    request: Request, paperless_id: int, body: MetadataPatchIn
) -> PaperlessDocumentOut:
    """Speichert Änderungen der Kernfelder; Konflikt-, Bestätigungs- und Feldfehler siehe D5."""
    _paperless_id(paperless_id)
    sync = _sync(request)
    missing = [f for f in _ORIG_REQUIRED if f not in body.orig.model_fields_set]
    if missing:
        raise ApiError(
            422,
            "invalid_request",
            "Der Ausgangsstand (orig) muss alle Kernfelder nennen.",
            {"missing": missing},
        )
    orig = _form_of(body.orig)
    form = _form_of(body.changes, base=orig)
    if body.changes.new_tags and any("," in n for n in body.changes.new_tags):
        raise ApiError(
            422,
            "invalid",
            "Bitte die markierten Felder prüfen.",
            {"fields": {"tags": "Ein Tag-Name darf kein Komma enthalten."}},
        )
    try:
        with _unknown_is_404():
            await sync.save_metadata(
                paperless_id,
                form,
                orig,
                body.modified,
                confirm_new=body.confirm_new,
                user=_acting_user(request),
            )
    except MetadataError as exc:
        if exc.status == 422 and exc.edit is None:
            # Ohne Formular gibt es das Dokument nicht (mehr).
            raise _not_found() from exc
        raise _metadata_api_error(exc, sync, form, "__all__") from exc
    return await _load_document(request, paperless_id)


@router.post(
    "/api/v1/paperless/{paperless_id}/notes",
    response_model=PaperlessDocumentOut,
    status_code=201,
    dependencies=[Depends(require_archive)],
)
async def paperless_note_add(
    request: Request, paperless_id: int, body: NoteIn
) -> PaperlessDocumentOut:
    _paperless_id(paperless_id)
    sync = _sync(request)
    try:
        with _unknown_is_404():
            await sync.add_note(paperless_id, body.text, _acting_user(request))
    except MetadataError as exc:
        raise _metadata_api_error(exc, sync, None, "text") from exc
    return await _load_document(request, paperless_id)


@router.delete(
    "/api/v1/paperless/{paperless_id}/notes/{note_id}",
    status_code=204,
    dependencies=[Depends(require_archive)],
)
async def paperless_note_delete(request: Request, paperless_id: int, note_id: int) -> Response:
    _paperless_id(paperless_id)
    if not 1 <= note_id <= MAX_ID:
        raise _not_found("Notiz nicht gefunden.")
    sync = _sync(request)
    try:
        with _unknown_is_404():
            await sync.delete_note(paperless_id, note_id, _acting_user(request))
    except MetadataError as exc:
        raise _metadata_api_error(exc, sync, None, "__all__") from exc
    return Response(status_code=204)


@router.delete(
    "/api/v1/paperless/{paperless_id}", status_code=204, dependencies=[Depends(require_archive)]
)
async def paperless_delete(request: Request, paperless_id: int) -> Response:
    """Verschiebt das Dokument in den Paperless-Papierkorb und räumt Lectors Bezüge ab. Ein
    schon fehlendes Dokument zählt wie im Web als gelöscht."""
    _paperless_id(paperless_id)
    sync = _sync(request)
    try:
        await sync.delete_document(paperless_id, _acting_user(request))
    except MetadataError as exc:
        raise _metadata_api_error(exc, sync, None, "__all__") from exc
    return Response(status_code=204)


# ---- Empfänger (2.5) --------------------------------------------------------------------


@router.get(
    "/api/v1/recipients",
    response_model=RecipientListOut,
    dependencies=[Depends(require_recipients)],
)
async def recipients(
    request: Request,
    q: str | None = Query(None),
    missing: bool = Query(False),
    page: int = Query(1, ge=1),
) -> RecipientListOut:
    ctx = await _sync(request).recipient_list_context(page, (q or "").strip() or None, missing)
    return RecipientListOut(
        rows=[
            RecipientRowOut(
                paperless_id=r.paperless_id,
                title=r.title,
                correspondent=r.correspondent,
                document_date=_day(r.document_date),
                current_recipient=r.current_recipient,
                suggestion=(
                    RecipientCacheOut(
                        label=r.cache.suggested_label,
                        confidence=r.cache.confidence,
                        reasoning=r.cache.reasoning,
                        status=str(r.cache.status.value),
                    )
                    if r.cache is not None
                    else None
                ),
            )
            for r in ctx["rows"]
        ],
        options=list(ctx["options"]),
        field_present=ctx["field_present"],
        count=ctx["count"],
        page=ctx["page"],
        total_pages=ctx["total_pages"],
    )


@router.put(
    "/api/v1/paperless/{paperless_id}/recipient",
    response_model=RecipientSetOut,
    dependencies=[Depends(require_recipients)],
)
async def recipient_set(request: Request, paperless_id: int, body: RecipientIn) -> RecipientSetOut:
    """Setzt den Empfänger (oder entfernt ihn mit `null`/leer); unbekannte Auswahl: 422."""
    _paperless_id(paperless_id)
    label = (body.recipient or "").strip() or None
    with _unknown_is_404():
        ok = await _sync(request).set_recipient(paperless_id, label)
    if not ok:
        raise ApiError(
            422,
            "invalid_recipient",
            "Dieser Empfänger ist in Paperless nicht als Auswahl vorhanden.",
        )
    return RecipientSetOut(paperless_id=paperless_id, recipient=label)


@router.post(
    "/api/v1/paperless/{paperless_id}/recipient/suggestion",
    response_model=RecipientSuggestionResultOut,
    dependencies=[Depends(require_recipient_suggestions)],
)
async def recipient_suggestion(request: Request, paperless_id: int) -> RecipientSuggestionResultOut:
    """Fordert einen KI-Vorschlag für ein Dokument an (kann ihn je nach Sicherheit gleich
    anwenden, wie im Web); `suggestion` ist `null`, wenn es keinen Vorschlag gibt."""
    _paperless_id(paperless_id)
    with _unknown_is_404():
        result = await _sync(request).suggest_recipient(paperless_id)
    if result is None:
        return RecipientSuggestionResultOut(suggestion=None)
    return RecipientSuggestionResultOut(
        suggestion=RecipientSuggestionOut(
            label=result.label,
            confidence=result.confidence,
            reasoning=result.reasoning,
            it_probability=result.it_probability,
        )
    )
