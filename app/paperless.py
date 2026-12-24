"""Asynchroner Client für die Paperless-ngx-REST-API (https://docs.paperless-ngx.com/api/).

Dieses Modul kapselt ausschließlich die HTTP-Aufrufe, die das entkoppelte GiroCode-/SevDesk-
Feature benötigt: Rechnungen über Dokumententyp + Tag finden, Inhalt/Korrespondent/Originaldatei
lesen sowie Custom Fields, Tags und Notizen zurückschreiben. Authentifizierung per API-Token
(``Authorization: Token <token>``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from dataclasses import field as dc_field
from urllib.parse import unquote

import httpx

from .masterdata_kinds import CORRESPONDENT, MasterKind, get_kind

log = logging.getLogger("lector.paperless")

_DISPOSITION_PARAM = re.compile(
    r';\s*(?P<key>[A-Za-z0-9_.*-]+)\s*=\s*(?:"(?P<quoted>(?:[^"\\]|\\.)*)"|(?P<token>[^;]*))'
)


def filename_from_disposition(disposition: str, fallback: str) -> str:
    """Dateiname aus ``Content-Disposition``, ``filename*`` (RFC 5987) vor ``filename``.

    Paperless schickt beide Parameter, etwa
    ``attachment; filename="a.pdf"; filename*=utf-8''a.pdf``. Fehlt jeder Name oder ist der
    kodierte unlesbar, gilt ``fallback``. Herkunft: JAC-Fork von Lector (Change
    `fork-rueckfluss`).
    """
    params: dict[str, str] = {}
    for m in _DISPOSITION_PARAM.finditer(disposition or ""):
        value = m.group("quoted")
        value = re.sub(r"\\(.)", r"\1", value) if value is not None else m.group("token")
        params.setdefault(m.group("key").lower(), value.strip())
    extended = params.get("filename*", "")
    # Form nach RFC 5987: Zeichensatz'Sprache'Wert; die Sprache darf leer sein oder fehlen.
    if extended.count("'") >= 2:
        charset, _, rest = extended.partition("'")
        _, _, encoded = rest.partition("'")
        try:
            name = unquote(encoded, encoding=charset or "utf-8", errors="strict")
        except (LookupError, UnicodeDecodeError):
            name = ""
        if name.strip():
            return name.strip()
    name = params.get("filename", "")
    return name if name else fallback

# Paperless-Datentyp je Rückschrieb-Feld.
CF_TYPE_STRING = "string"
CF_TYPE_DATE = "date"
CF_TYPE_BOOLEAN = "boolean"
CF_TYPE_SELECT = "select"


@dataclass
class PaperlessDocument:
    id: int
    title: str
    content: str
    correspondent_id: int | None
    document_type_id: int | None
    tag_ids: list[int]
    custom_fields: list[dict]
    original_file_name: str | None
    # Dokumentdatum aus Paperless (ISO-8601, Feld ``created``).
    created: str | None = None
    # Hinzufügedatum (ISO-8601, Feld ``added``), Archivnummer (ASN) und Seitenzahl, falls
    # Paperless sie liefert.
    added: str | None = None
    archive_serial_number: int | None = None
    page_count: int | None = None
    # Änderungszeitpunkt aus Paperless (ISO-8601, Feld ``modified``); dient der Konflikterkennung.
    modified: str | None = None


@dataclass
class NoteEntry:
    """Eine Paperless-Notiz mit Verfasser und Zeitpunkt (nur zur Anzeige)."""

    text: str
    author: str | None
    created: str | None
    # Notiz-ID aus Paperless (nötig zum Löschen einer einzelnen Notiz).
    id: int | None = None


@dataclass
class SelectField:
    """Ein Paperless-Custom-Field vom Typ ``select`` inkl. Optionen-Mapping.

    Bei select-Feldern ist der gespeicherte Wert die Options-ID (z.B. ``a4B0i4oDHTPB9g2M``),
    nicht das sichtbare Label. ``label_to_id`` / ``id_to_label`` übersetzen zwischen beidem.
    """

    field_id: int
    label_to_id: dict[str, str] = dc_field(default_factory=dict)
    id_to_label: dict[str, str] = dc_field(default_factory=dict)

    @property
    def labels(self) -> list[str]:
        return list(self.label_to_id.keys())


@dataclass
class DocumentPage:
    """Eine Seite der paginierten Dokumentliste."""

    documents: list[PaperlessDocument]
    count: int
    page: int
    page_size: int

    @property
    def total_pages(self) -> int:
        if self.page_size <= 0:
            return 1
        return max(1, (self.count + self.page_size - 1) // self.page_size)


class PaperlessError(RuntimeError):
    pass


class PaperlessFieldError(PaperlessError):
    """Paperless lehnt eine Schreibanfrage mit 400 ab; ``errors`` ordnet Feld und Meldung zu.

    Schlüssel ist der Paperless-Feldname (``non_field_errors`` für Allgemeines); bei einer
    Antwort ohne lesbares JSON steht der Text unter ``__all__``.
    """

    def __init__(self, errors: dict[str, str]) -> None:
        self.errors = errors
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()) or "Ungültige Eingabe")


def _field_errors(resp: httpx.Response) -> dict[str, str]:
    """Liest die Feldfehler einer 400-Antwort (``{"feld": ["meldung"]}``)."""
    try:
        data = resp.json()
    except ValueError:
        return {"__all__": resp.text[:200]}
    if not isinstance(data, dict) or not data:
        return {"__all__": resp.text[:200]}
    errors: dict[str, str] = {}
    for key, value in data.items():
        if isinstance(value, list):
            value = value[0] if value else ""
        errors[str(key)] = str(value)
    return errors


def _raise_for_write(resp: httpx.Response) -> None:
    """400 wird zum Feldfehler, alles andere Fehlerhafte zum ``HTTPStatusError``."""
    if resp.status_code == 400:
        raise PaperlessFieldError(_field_errors(resp))
    resp.raise_for_status()


class PaperlessPermissionError(PaperlessError):
    """Paperless lehnt eine Aktion mit 403 ab: Lectors Token hat dafür keine Berechtigung."""


def _raise_for_merge(resp: httpx.Response) -> None:
    """Wie ``_raise_for_write``, zusätzlich wird 403 zur eigenen Fehlerart (Change
    korrespondenten-zusammenfuehren)."""
    if resp.status_code == 403:
        raise PaperlessPermissionError("Paperless verweigert die Aktion: Berechtigung fehlt (403)")
    _raise_for_write(resp)


# Höchstzahl Dokumente je Sammeländerung und je ``id__in``-Filter.
BULK_EDIT_CHUNK = 500
ID_FILTER_CHUNK = 200


def correspondent_snapshot(item: dict) -> dict:
    """Die Einstellungen eines Korrespondenten (Antwort mit full_perms) zum Wiederanlegen."""
    return CORRESPONDENT.snapshot(item)


class TooManyHitsError(PaperlessError):
    """Eine Filtersuche lieferte mehr als ``FIND_MAX_HITS`` Treffer.

    Bei einer Prüfsummensuche heißt das: Der Filter wird nicht unterstützt (Abbruch). Bei
    einer Namenssuche kann es schlicht ein häufiger Name sein (mehrdeutig).
    """


# Mehr Treffer als das gelten bei `find_documents` als Zeichen, dass Paperless einen
# Filter nicht kennt: Unbekannte Filter werden stillschweigend ignoriert, die Antwort ist
# dann der gesamte Bestand.
FIND_MAX_HITS = 5


@dataclass
class DocumentHit:
    """Treffer einer gefilterten Dokumentsuche (nur die abgefragten Felder)."""

    id: int
    original_file_name: str | None = None
    added: str | None = None


class PaperlessClient:
    def __init__(self, base_url: str, token: str, *, timeout: float = 30.0) -> None:
        if not base_url or not token:
            raise PaperlessError("PAPERLESS_URL und PAPERLESS_TOKEN müssen gesetzt sein")
        self._base = base_url.rstrip("/")
        # follow_redirects: Paperless liefert paginierte ``next``-URLs teils mit http-Schema,
        # was hinter einem HTTPS-Proxy einen 308-Redirect auslöst — der muss verfolgt werden.
        # Wartezeit auf asynchrone Paperless-Aufträge (Sammeländerung), siehe ``set_correspondent``.
        self.task_timeout = 60.0
        self.task_poll_interval = 1.0
        self._client = httpx.AsyncClient(
            base_url=self._base,
            headers={"Authorization": f"Token {token}", "Accept": "application/json"},
            timeout=timeout,
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> PaperlessClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ---- Lesen -----------------------------------------------------------

    async def _paged(self, path: str, params: dict | None = None) -> list[dict]:
        """Liest alle Seiten einer paginierten Listen-Antwort ein."""
        results: list[dict] = []
        url: str | None = path
        first = True
        while url:
            resp = await self._client.get(url, params=params if first else None)
            resp.raise_for_status()
            data = resp.json()
            results.extend(data.get("results", []))
            url = data.get("next")
            first = False
        return results

    async def resolve_document_type_id(self, name: str) -> int | None:
        items = await self._paged("/api/document_types/", {"name__iexact": name})
        for item in items:
            if item.get("name", "").lower() == name.lower():
                return int(item["id"])
        return int(items[0]["id"]) if items else None

    async def list_documents(
        self, *, document_type_id: int | None = None, tag_ids: list[int] | None = None
    ) -> list[PaperlessDocument]:
        params: dict[str, object] = {"page_size": 100, "ordering": "-created"}
        if document_type_id is not None:
            params["document_type__id"] = document_type_id
        if tag_ids:
            params["tags__id__all"] = ",".join(str(t) for t in tag_ids)
        raw = await self._paged("/api/documents/", params)
        return [self._to_document(item) for item in raw]

    async def search_documents(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        query: str | None = None,
        ordering: str = "-created",
        missing_field_id: int | None = None,
        correspondent_id: int | None = None,
        document_type_id: int | None = None,
        tag_ids: list[int] | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
    ) -> DocumentPage:
        """Liefert eine einzelne, paginierte Seite der Dokumentliste.

        ``missing_field_id`` filtert über ``custom_field_query`` auf Dokumente, bei denen das
        angegebene Custom Field NICHT gesetzt ist (Operator ``exists=false``).

        Die übrigen Filter gehören dem Archiv und reichen unverändert an Paperless durch:
        Korrespondent und Dokumenttyp je eine ID, ``tag_ids`` mit allen Tags (``tags__id__all``),
        ``created_from``/``created_to`` als ISO-Datum (``YYYY-MM-DD``, beide Grenzen inklusive).
        Ohne diese Angaben bleibt die Anfrage dieselbe wie zuvor.
        """
        params: dict[str, object] = {
            "page": page,
            "page_size": page_size,
            "ordering": ordering,
        }
        if query:
            params["query"] = query
        if missing_field_id is not None:
            params["custom_field_query"] = json.dumps(
                ["AND", [[missing_field_id, "exists", False]]]
            )
        if correspondent_id is not None:
            params["correspondent__id__in"] = str(correspondent_id)
        if document_type_id is not None:
            params["document_type__id__in"] = str(document_type_id)
        if tag_ids:
            params["tags__id__all"] = ",".join(str(t) for t in tag_ids)
        if created_from:
            params["created__date__gte"] = created_from
        if created_to:
            params["created__date__lte"] = created_to
        resp = await self._client.get("/api/documents/", params=params)
        resp.raise_for_status()
        data = resp.json()
        docs = [self._to_document(item) for item in data.get("results", [])]
        return DocumentPage(
            documents=docs, count=int(data.get("count", 0)), page=page, page_size=page_size
        )

    async def find_documents(
        self, *, fields: str = "id,original_file_name,added", **filters: str
    ) -> list[DocumentHit]:
        """Sucht Dokumente über Filterparameter (z. B. ``checksum__iexact``).

        Fragt nur die Felder aus ``fields`` ab und liest eine einzelne, kleine Seite.
        Paperless ignoriert unbekannte Filter lautlos und liefert dann den ganzen Bestand;
        meldet die Antwort mehr als ``FIND_MAX_HITS`` Treffer, wirft die Methode deshalb
        ``PaperlessError`` statt das Ergebnis weiterzugeben.
        """
        params: dict[str, object] = {
            "page_size": FIND_MAX_HITS + 1,
            "fields": fields,
            **filters,
        }
        resp = await self._client.get("/api/documents/", params=params)
        resp.raise_for_status()
        data = resp.json()
        results = data.get("results", [])
        count = int(data.get("count", len(results)))
        if count > FIND_MAX_HITS or len(results) > FIND_MAX_HITS:
            raise TooManyHitsError(
                f"Filter nicht unterstützt: {count} Treffer für {sorted(filters)}"
            )
        return [
            DocumentHit(
                id=int(item["id"]),
                original_file_name=item.get("original_file_name"),
                added=item.get("added"),
            )
            for item in results
        ]

    async def get_document(self, doc_id: int) -> PaperlessDocument:
        resp = await self._client.get(f"/api/documents/{doc_id}/")
        resp.raise_for_status()
        return self._to_document(resp.json())

    async def get_correspondent_name(self, correspondent_id: int) -> str | None:
        resp = await self._client.get(f"/api/correspondents/{correspondent_id}/")
        resp.raise_for_status()
        return resp.json().get("name")

    async def correspondent_map(self) -> dict[int, str]:
        """Liefert ``{id: name}`` aller Korrespondenten (eine paginierte Abfrage)."""
        items = await self._paged("/api/correspondents/")
        return {int(c["id"]): c.get("name", "") for c in items if c.get("id") is not None}

    async def _name_map(self, path: str) -> dict[int, str]:
        items = await self._paged(path)
        return {int(i["id"]): str(i.get("name") or "") for i in items if i.get("id") is not None}

    async def document_type_map(self) -> dict[int, str]:
        """Liefert ``{id: name}`` aller Dokumenttypen."""
        return await self._name_map("/api/document_types/")

    async def tag_map(self) -> dict[int, str]:
        """Liefert ``{id: name}`` aller Tags."""
        return await self._name_map("/api/tags/")

    async def custom_field_map(self) -> dict[int, str]:
        """Liefert ``{id: name}`` aller Custom Fields."""
        return await self._name_map("/api/custom_fields/")

    async def download_original(self, doc_id: int) -> tuple[bytes, str]:
        resp = await self._client.get(
            f"/api/documents/{doc_id}/download/", params={"original": "true"}
        )
        resp.raise_for_status()
        filename = filename_from_disposition(
            resp.headers.get("Content-Disposition", ""), f"{doc_id}.bin"
        )
        return resp.content, filename

    async def download_preview(self, doc_id: int) -> tuple[bytes, str]:
        """Lädt die Vorschau (durchsuchbares PDF) eines Dokuments inkl. Content-Type.

        Wird vom Lector-Backend an die UI weitergereicht, damit die Vorschau über
        Lectors eigene Origin läuft (Token-Auth serverseitig, kein X-Frame-Options-/
        CORS-Problem).
        """
        resp = await self._client.get(f"/api/documents/{doc_id}/preview/")
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "application/pdf")
        return resp.content, content_type

    @staticmethod
    def _to_document(item: dict) -> PaperlessDocument:
        return PaperlessDocument(
            id=int(item["id"]),
            title=item.get("title") or "",
            content=item.get("content") or "",
            correspondent_id=item.get("correspondent"),
            document_type_id=item.get("document_type"),
            tag_ids=list(item.get("tags") or []),
            custom_fields=list(item.get("custom_fields") or []),
            original_file_name=item.get("original_file_name"),
            created=item.get("created"),
            added=item.get("added"),
            archive_serial_number=item.get("archive_serial_number"),
            page_count=item.get("page_count"),
            modified=item.get("modified"),
        )

    # ---- Metadaten schreiben ---------------------------------------------

    async def patch_document(self, doc_id: int, payload: dict) -> PaperlessDocument:
        """Ändert Metadaten per PATCH; 400 wird zu ``PaperlessFieldError``."""
        resp = await self._client.patch(f"/api/documents/{doc_id}/", json=payload)
        _raise_for_write(resp)
        return self._to_document(resp.json())

    async def _create_named(self, path: str, name: str) -> int:
        # matching_algorithm 0 = "None": Paperless soll das Neue nicht automatisch zuweisen.
        resp = await self._client.post(path, json={"name": name, "matching_algorithm": 0})
        _raise_for_write(resp)
        return int(resp.json()["id"])

    async def create_correspondent(self, name: str) -> int:
        return await self._create_named("/api/correspondents/", name)

    async def create_document_type(self, name: str) -> int:
        return await self._create_named("/api/document_types/", name)

    async def create_tag(self, name: str) -> int:
        return await self._create_named("/api/tags/", name)

    async def asn_taken(self, asn: int, exclude_id: int) -> bool:
        """True, wenn ein anderes Dokument die Archivnummer ``asn`` trägt."""
        resp = await self._client.get(
            "/api/documents/", params={"archive_serial_number": asn, "page_size": 1}
        )
        resp.raise_for_status()
        return any(item.get("id") != exclude_id for item in resp.json().get("results", []))

    async def delete_document(self, doc_id: int) -> None:
        """Löscht das Dokument (Paperless legt es in den Papierkorb)."""
        resp = await self._client.delete(f"/api/documents/{doc_id}/")
        resp.raise_for_status()

    # ---- Korrespondenten zusammenführen (Change korrespondenten-zusammenfuehren) ----

    async def is_superuser(self) -> bool:
        """Ob der Paperless-Nutzer des Tokens Superuser ist (`GET /api/ui_settings/`, Feld
        `user.is_superuser`; Paperless-ngx 3.6.2)."""
        resp = await self._client.get("/api/ui_settings/")
        resp.raise_for_status()
        data = resp.json()
        user = data.get("user") if isinstance(data, dict) else None
        return isinstance(user, dict) and user.get("is_superuser") is True

    async def list_full(self, kind: MasterKind | str) -> list[dict]:
        """Alle Einträge der Art mit Dokumentzahl, Einstellungen und Berechtigungen (full_perms).

        Bei Tags enthält jeder Eintrag zusätzlich parent (ID des Ober-Tags) und children.
        """
        k = get_kind(kind)
        return await self._paged(f"/api/{k.path}/", {"full_perms": "true", "page_size": 500})

    async def list_correspondents_full(self) -> list[dict]:
        """Alle Korrespondenten mit Dokumentzahl, Zuordnungseinstellungen und Berechtigungen."""
        return await self.list_full(CORRESPONDENT)

    async def list_document_types_full(self) -> list[dict]:
        return await self.list_full("document_type")

    async def list_tags_full(self) -> list[dict]:
        return await self.list_full("tag")

    async def document_ids_for(self, kind: MasterKind | str, entry_id: int) -> list[int]:
        """IDs aller Dokumente, die dem Eintrag der Art zugeordnet sind (Tags: tragen ihn)."""
        k = get_kind(kind)
        items = await self._paged(
            "/api/documents/",
            {k.doc_filter: entry_id, "fields": "id", "page_size": 500},
        )
        return [int(i["id"]) for i in items if i.get("id") is not None]

    async def document_ids_with(
        self, kind: MasterKind | str, entry_id: int, doc_ids: list[int]
    ) -> list[int]:
        """Teilmenge von doc_ids, die heute noch dem Eintrag der Art zugeordnet ist."""
        k = get_kind(kind)
        found: list[int] = []
        for start in range(0, len(doc_ids), ID_FILTER_CHUNK):
            chunk = doc_ids[start : start + ID_FILTER_CHUNK]
            items = await self._paged(
                "/api/documents/",
                {
                    k.doc_filter: entry_id,
                    "id__in": ",".join(str(i) for i in chunk),
                    "fields": "id",
                    "page_size": 500,
                },
            )
            found.extend(int(i["id"]) for i in items if i.get("id") is not None)
        return found

    async def existing_document_ids(self, doc_ids: list[int]) -> list[int]:
        """Teilmenge von doc_ids, die in Paperless noch existieren (und sichtbar sind)."""
        found: list[int] = []
        for start in range(0, len(doc_ids), ID_FILTER_CHUNK):
            chunk = doc_ids[start : start + ID_FILTER_CHUNK]
            items = await self._paged(
                "/api/documents/",
                {"id__in": ",".join(str(i) for i in chunk), "fields": "id", "page_size": 500},
            )
            found.extend(int(i["id"]) for i in items if i.get("id") is not None)
        return found

    async def document_ids_for_correspondent(self, correspondent_id: int) -> list[int]:
        """IDs aller Dokumente, die dem Korrespondenten zugeordnet sind."""
        return await self.document_ids_for(CORRESPONDENT, correspondent_id)

    async def document_ids_with_correspondent(
        self, correspondent_id: int, doc_ids: list[int]
    ) -> list[int]:
        """Teilmenge von ``doc_ids``, die heute noch dem Korrespondenten zugeordnet ist."""
        return await self.document_ids_with(CORRESPONDENT, correspondent_id, doc_ids)

    async def _bulk_edit(self, doc_ids: list[int], method: str, parameters: dict) -> None:
        """Sammeländerung in Blöcken zu 500.

        Paperless führt bulk_edit asynchron aus und antwortet mit einer task_id; die Methode
        wartet je Block auf den Auftrag (task_timeout) und wirft PaperlessError, wenn er
        scheitert oder nicht rechtzeitig fertig wird. 403 wird zu PaperlessPermissionError,
        400 zu PaperlessFieldError.
        """
        for start in range(0, len(doc_ids), BULK_EDIT_CHUNK):
            chunk = doc_ids[start : start + BULK_EDIT_CHUNK]
            resp = await self._client.post(
                "/api/documents/bulk_edit/",
                json={"documents": chunk, "method": method, "parameters": parameters},
            )
            _raise_for_merge(resp)
            data = resp.json() if resp.content else None
            task_id = data.get("task_id") if isinstance(data, dict) else None
            if task_id:
                await self._wait_for_task(str(task_id))

    async def set_correspondent(self, doc_ids: list[int], correspondent_id: int) -> None:
        """Hängt Dokumente per Sammeländerung auf den Korrespondenten um (Blöcke zu 500)."""
        await self._bulk_edit(
            doc_ids, "set_correspondent", {"correspondent": correspondent_id}
        )

    async def set_document_type(self, doc_ids: list[int], document_type_id: int) -> None:
        """Setzt per Sammeländerung den Dokumenttyp (Blöcke zu 500, wartet auf den Auftrag)."""
        await self._bulk_edit(doc_ids, "set_document_type", {"document_type": document_type_id})

    async def modify_tags(
        self, doc_ids: list[int], add_tags: list[int], remove_tags: list[int]
    ) -> None:
        """Hängt Tags an und/oder ab (Blöcke zu 500, wartet auf den Auftrag).

        Paperless verlangt beide Listen (auch leer). Beim Hinzufügen hängt es die Ober-Tags mit
        an, beim Entfernen nimmt es die Unter-Tags mit ab.
        """
        await self._bulk_edit(
            doc_ids, "modify_tags", {"add_tags": add_tags, "remove_tags": remove_tags}
        )

    async def reassign_documents(
        self, kind: MasterKind | str, doc_ids: list[int], target_id: int, source_id: int
    ) -> None:
        """Hängt Dokumente vom Eintrag source_id auf target_id um (je Art die passende
        Sammeländerung). Bei Korrespondenten und Dokumenttypen ist source_id ohne Wirkung."""
        k = get_kind(kind)
        await self._bulk_edit(doc_ids, k.bulk_method, k.bulk_parameters(target_id, source_id))

    async def _wait_for_task(self, task_id: str) -> None:
        deadline = time.monotonic() + self.task_timeout
        while True:
            resp = await self._client.get("/api/tasks/", params={"task_id": task_id})
            resp.raise_for_status()
            data = resp.json()
            items = data.get("results", []) if isinstance(data, dict) else data
            for task in items:
                status = str(task.get("status") or "").upper()
                if status == "SUCCESS":
                    return
                if status in ("FAILURE", "REVOKED"):
                    raise PaperlessError(
                        "Sammeländerung in Paperless fehlgeschlagen: "
                        f"{task.get('result') or status}"
                    )
            if time.monotonic() >= deadline:
                raise PaperlessError(
                    "Sammeländerung in Paperless nicht innerhalb von "
                    f"{self.task_timeout:g} s fertig"
                )
            await asyncio.sleep(self.task_poll_interval)

    async def create_full(self, kind: MasterKind | str, snapshot: dict) -> int:
        """Legt einen Eintrag der Art mit den gespeicherten Einstellungen an (neue ID)."""
        k = get_kind(kind)
        payload: dict[str, object] = {
            "name": snapshot["name"],
            "match": snapshot.get("match") or "",
            "matching_algorithm": snapshot.get("matching_algorithm", 0),
            "is_insensitive": snapshot.get("is_insensitive", True),
            **k.create_extra(snapshot),
        }
        if snapshot.get("owner") is not None:
            payload["owner"] = snapshot["owner"]
        if snapshot.get("permissions"):
            payload["set_permissions"] = snapshot["permissions"]
        resp = await self._client.post(f"/api/{k.path}/", json=payload)
        _raise_for_merge(resp)
        return int(resp.json()["id"])

    async def delete_entry(self, kind: MasterKind | str, entry_id: int) -> None:
        """Löscht den Eintrag der Art; seine Dokumente verlieren dabei die Zuordnung."""
        k = get_kind(kind)
        resp = await self._client.delete(f"/api/{k.path}/{entry_id}/")
        _raise_for_merge(resp)

    async def create_correspondent_full(self, snapshot: dict) -> int:
        """Legt einen Korrespondenten mit den gespeicherten Einstellungen an (neue ID)."""
        return await self.create_full(CORRESPONDENT, snapshot)

    async def delete_correspondent(self, correspondent_id: int) -> None:
        """Löscht den Korrespondenten; seine Dokumente verlieren dabei die Zuordnung."""
        await self.delete_entry(CORRESPONDENT, correspondent_id)

    # ---- Custom Fields ---------------------------------------------------

    async def list_custom_fields(self) -> list[dict]:
        return await self._paged("/api/custom_fields/")

    async def ensure_custom_field(self, name: str, data_type: str) -> int:
        """Gibt die ID des Custom Fields zurück; legt es bei Bedarf an."""
        for field in await self.list_custom_fields():
            if field.get("name", "").lower() == name.lower():
                return int(field["id"])
        resp = await self._client.post(
            "/api/custom_fields/", json={"name": name, "data_type": data_type}
        )
        resp.raise_for_status()
        log.info("Custom Field '%s' (%s) in Paperless angelegt", name, data_type)
        return int(resp.json()["id"])

    async def resolve_select_field(self, name: str) -> SelectField | None:
        """Sucht ein ``select``-Custom-Field nach Namen und liest seine Optionen ein.

        Legt NICHTS an — das Feld und seine Optionen werden in Paperless gepflegt.
        """
        for fld in await self.list_custom_fields():
            if fld.get("name", "").lower() != name.lower():
                continue
            if fld.get("data_type") != CF_TYPE_SELECT:
                log.warning(
                    "Custom Field '%s' ist kein select-Feld (Typ %s)", name, fld.get("data_type")
                )
                return None
            return self._select_field_of(fld)
        log.warning("Select-Custom-Field '%s' in Paperless nicht gefunden", name)
        return None

    @staticmethod
    def _select_field_of(fld: dict) -> SelectField:
        options = (fld.get("extra_data") or {}).get("select_options") or []
        label_to_id: dict[str, str] = {}
        id_to_label: dict[str, str] = {}
        for opt in options:
            opt_id, label = opt.get("id"), opt.get("label")
            if opt_id and label:
                label_to_id[label] = opt_id
                id_to_label[opt_id] = label
        return SelectField(
            field_id=int(fld["id"]), label_to_id=label_to_id, id_to_label=id_to_label
        )

    async def ensure_select_field(
        self, name: str, labels: list[str], *, create: bool
    ) -> SelectField | None:
        """Löst ein select-Feld auf; mit create legt es Feld und fehlende Optionen an.

        Optionen werden ohne Groß-/Kleinschreibung verglichen. Bestehende Optionen bleiben mit
        ihrer ID erhalten, neue hängen ohne ID an (Paperless vergibt sie). Ohne create
        bleibt Paperless unverändert; fehlt das Feld, ist das Ergebnis None.
        """
        fld = next(
            (f for f in await self.list_custom_fields()
             if f.get("name", "").lower() == name.lower()),
            None,
        )
        if fld is None:
            if not create:
                log.warning("Select-Custom-Field '%s' in Paperless nicht gefunden", name)
                return None
            resp = await self._client.post(
                "/api/custom_fields/",
                json={
                    "name": name,
                    "data_type": CF_TYPE_SELECT,
                    "extra_data": {"select_options": [{"label": label} for label in labels]},
                },
            )
            resp.raise_for_status()
            log.info("Custom Field '%s' (select) in Paperless angelegt", name)
            return self._select_field_of(resp.json())
        if fld.get("data_type") != CF_TYPE_SELECT:
            log.warning(
                "Custom Field '%s' ist kein select-Feld (Typ %s)", name, fld.get("data_type")
            )
            return None
        existing = list((fld.get("extra_data") or {}).get("select_options") or [])
        have = {str(o.get("label", "")).casefold() for o in existing}
        missing = [label for label in labels if label.casefold() not in have]
        if missing and create:
            options = [*existing, *({"label": label} for label in missing)]
            resp = await self._client.patch(
                f"/api/custom_fields/{fld['id']}/",
                json={"extra_data": {"select_options": options}},
            )
            resp.raise_for_status()
            log.info("Custom Field '%s': Optionen %s ergänzt", name, ", ".join(missing))
            fld = resp.json()
        return self._select_field_of(fld)

    @staticmethod
    def select_value(doc: PaperlessDocument, field_id: int) -> str | None:
        """Liest den gesetzten Options-ID-Wert eines select-Feldes aus einem Dokument."""
        for cf in doc.custom_fields:
            if int(cf.get("field")) == field_id:
                value = cf.get("value")
                return str(value) if value else None
        return None

    async def set_custom_fields(self, doc_id: int, values: dict[int, object]) -> None:
        """Setzt/aktualisiert Custom-Field-Werte, ohne bestehende Felder zu verlieren."""
        current = await self.get_document(doc_id)
        merged: dict[int, object] = {
            int(cf["field"]): cf.get("value") for cf in current.custom_fields
        }
        merged.update(values)
        payload = {"custom_fields": [{"field": fid, "value": val} for fid, val in merged.items()]}
        resp = await self._client.patch(f"/api/documents/{doc_id}/", json=payload)
        resp.raise_for_status()

    # ---- Tags ------------------------------------------------------------

    async def list_tags(self) -> list[dict]:
        return await self._paged("/api/tags/")

    async def ensure_tag(self, name: str) -> int:
        for tag in await self.list_tags():
            if tag.get("name", "").lower() == name.lower():
                return int(tag["id"])
        resp = await self._client.post("/api/tags/", json={"name": name})
        resp.raise_for_status()
        log.info("Tag '%s' in Paperless angelegt", name)
        return int(resp.json()["id"])

    async def add_tags(self, doc_id: int, tag_ids: list[int]) -> None:
        current = await self.get_document(doc_id)
        merged = sorted(set(current.tag_ids) | set(tag_ids))
        if merged == sorted(current.tag_ids):
            return
        resp = await self._client.patch(f"/api/documents/{doc_id}/", json={"tags": merged})
        resp.raise_for_status()

    async def has_tag(self, doc: PaperlessDocument, tag_id: int) -> bool:
        return tag_id in doc.tag_ids

    # ---- Notizen ---------------------------------------------------------

    async def add_note(self, doc_id: int, note: str) -> None:
        resp = await self._client.post(f"/api/documents/{doc_id}/notes/", json={"note": note})
        resp.raise_for_status()

    async def delete_note(self, doc_id: int, note_id: int) -> None:
        resp = await self._client.delete(f"/api/documents/{doc_id}/notes/", params={"id": note_id})
        resp.raise_for_status()

    async def get_notes(self, doc_id: int) -> list[str]:
        """Liest die Texte aller Notizen eines Dokuments (z. B. für idempotenten Rückschrieb)."""
        resp = await self._client.get(f"/api/documents/{doc_id}/notes/")
        resp.raise_for_status()
        data = resp.json()
        items = data.get("results", []) if isinstance(data, dict) else data
        return [str(n.get("note") or "") for n in items if isinstance(n, dict)]

    async def get_note_entries(self, doc_id: int) -> list[NoteEntry]:
        """Liest die Notizen eines Dokuments mit Verfasser und Zeitpunkt (für die Anzeige).

        Der Verfasser kommt je nach Paperless-Version als Objekt (``username``, Vor-/Nachname)
        oder als ID; ohne Angabe bleibt er ``None``.
        """
        resp = await self._client.get(f"/api/documents/{doc_id}/notes/")
        resp.raise_for_status()
        data = resp.json()
        items = data.get("results", []) if isinstance(data, dict) else data
        entries: list[NoteEntry] = []
        for n in items:
            if not isinstance(n, dict):
                continue
            entries.append(
                NoteEntry(
                    text=str(n.get("note") or ""),
                    author=_note_author(n.get("user")),
                    created=n.get("created"),
                    id=int(n["id"]) if n.get("id") is not None else None,
                )
            )
        return entries


def _note_author(user: object) -> str | None:
    """Bildet den Verfassernamen einer Notiz (Objekt mit Namen oder ``username``)."""
    if isinstance(user, dict):
        full = " ".join(
            p for p in (user.get("first_name"), user.get("last_name")) if p
        ).strip()
        return full or user.get("username") or None
    return None
