"""Tests der Metadaten-Pflege in ``PaperlessSync`` (Change metadaten-pflege, Teil D):
Diff, Konflikt, Validierung, neue Stammdaten, Notizen und Löschen. Paperless ist durch
``httpx.MockTransport`` ersetzt."""

from __future__ import annotations

import json

import httpx
import pytest

from app.config import Settings
from app.models import SevdeskStatus
from app.paperless import PaperlessClient
from app.paperless_sync import MetadataError, MetadataForm, PaperlessSync
from app.repository import Repository

BASE = "http://paperless.invalid"


def _page(items):
    return httpx.Response(200, json={"count": len(items), "next": None, "results": items})


class FakePaperless:
    """Minimaler Paperless-Ersatz, der alle Anfragen mitschreibt."""

    def __init__(self, **doc):
        self.doc = {
            "id": 7, "title": "Telekom Rechnung", "content": "", "correspondent": 4,
            "document_type": 3, "tags": [1], "custom_fields": [], "created": "2026-03-04",
            "archive_serial_number": None, "modified": "2026-03-05T10:00:00Z",
            "notes": [], **doc,
        }  # fmt: skip
        self.requests: list[tuple[str, str, object]] = []
        self.corr = [{"id": 4, "name": "Telekom"}, {"id": 5, "name": "Allianz"}]
        self.types = [{"id": 3, "name": "Rechnung"}]
        self.tags = [{"id": 1, "name": "Auto"}, {"id": 2, "name": "Versicherung"}]
        self.fail: dict[tuple[str, str], httpx.Response] = {}
        self.next_id = 100
        self.taken_asn: set[str] = set()  # Archivnummern, die ein anderes Dokument trägt

    def patches(self):
        return [b for m, p, b in self.requests if m == "PATCH"]

    def writes(self):
        return [(m, p) for m, p, _ in self.requests if m != "GET"]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        m, p = request.method, request.url.path
        body = json.loads(request.content) if request.content else None
        self.requests.append((m, p, body))
        if (m, p) in self.fail:
            return self.fail[(m, p)]
        if p == "/api/correspondents/" and m == "GET":
            return _page(self.corr)
        if p == "/api/document_types/" and m == "GET":
            return _page(self.types)
        if p == "/api/tags/" and m == "GET":
            return _page(self.tags)
        if p == "/api/documents/" and m == "GET":
            asn = request.url.params.get("archive_serial_number")
            return _page([{"id": 99}] if asn is not None and asn in self.taken_asn else [])
        if p == "/api/custom_fields/":
            return _page([])
        if m == "POST" and p in ("/api/correspondents/", "/api/document_types/", "/api/tags/"):
            self.next_id += 1
            target = {"/api/correspondents/": self.corr, "/api/document_types/": self.types}.get(
                p, self.tags
            )
            target.append({"id": self.next_id, "name": body["name"]})
            return httpx.Response(201, json={"id": self.next_id, "name": body["name"]})
        if p == "/api/documents/7/notes/":
            if m == "GET":
                return httpx.Response(200, json=self.doc["notes"])
            return httpx.Response(200, json=[])
        if p == "/api/documents/7/":
            if m == "PATCH":
                self.doc.update(body)
                return httpx.Response(200, json=self.doc)
            if m == "DELETE":
                return httpx.Response(204)
            return httpx.Response(200, json=self.doc)
        return httpx.Response(404)


def _sync(tmp_path, fake: FakePaperless) -> PaperlessSync:
    sync = PaperlessSync(
        Settings(PAPERLESS_URL=BASE, PAPERLESS_TOKEN="token"), Repository(tmp_path / "t.db")
    )

    def make() -> PaperlessClient:
        client = PaperlessClient(BASE, "token")
        client._client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(fake))
        return client

    sync._paperless = make  # type: ignore[method-assign]
    return sync


ORIG = MetadataForm(
    title="Telekom Rechnung", created="2026-03-04", correspondent="Telekom",
    document_type="Rechnung", tag_ids=[1], new_tags="", asn="",
)  # fmt: skip
MOD = "2026-03-05T10:00:00Z"


def _form(**kw) -> MetadataForm:
    return MetadataForm(**{**ORIG.__dict__, "tag_ids": [1], **kw})


async def _save(sync, form, *, orig=ORIG, modified=MOD, confirm=False):
    await sync.save_metadata(7, form, orig, modified, confirm_new=confirm, user="sascha")


async def _fails(sync, form, status, **kw) -> MetadataError:
    with pytest.raises(MetadataError) as exc:
        await _save(sync, form, **kw)
    assert exc.value.status == status
    return exc.value


async def test_load_edit_view_fuellt_formular_und_listen(tmp_path):
    sync = _sync(tmp_path, FakePaperless(archive_serial_number=12))
    ev = await sync.load_edit_view(7)
    assert ev is not None
    assert ev.form.title == "Telekom Rechnung" and ev.form.asn == "12"
    assert ev.form.correspondent == "Telekom" and ev.form.tag_ids == [1]
    assert ev.orig == ev.form and ev.modified == MOD
    assert ev.correspondents == ["Allianz", "Telekom"]
    assert ev.tags == [(1, "Auto"), (2, "Versicherung")]


async def test_nur_geaenderte_felder_im_patch(tmp_path):
    fake = FakePaperless()
    await _save(_sync(tmp_path, fake), _form(title="Neuer Titel", asn="42"))
    assert fake.patches() == [{"title": "Neuer Titel", "archive_serial_number": 42}]


async def test_alle_felder_aendern_und_leeren(tmp_path):
    fake = FakePaperless()
    sync = _sync(tmp_path, fake)
    form = _form(created="2026-04-01", correspondent="", document_type="", tag_ids=[1, 2])
    await _save(sync, form)
    assert fake.patches() == [
        {"created": "2026-04-01", "correspondent": None, "document_type": None, "tags": [1, 2]}
    ]


async def test_nichts_geaendert_kein_patch(tmp_path):
    fake = FakePaperless()
    await _save(_sync(tmp_path, fake), _form())
    assert fake.requests == []


async def test_konflikt_409_mit_neuem_stand(tmp_path):
    fake = FakePaperless(title="In Paperless umbenannt", modified="2026-03-06T08:00:00Z")
    err = await _fails(_sync(tmp_path, fake), _form(asn="5"), 409)
    assert fake.patches() == []
    ev = err.edit
    assert ev is not None
    assert ev.form.asn == "5"  # Eingabe bleibt
    assert ev.orig.title == "In Paperless umbenannt" and ev.modified == "2026-03-06T08:00:00Z"
    # Titel hat der Nutzer nicht angefasst: neuer Paperless-Stand, kein Konflikt.
    assert ev.form.title == "In Paperless umbenannt"
    assert ev.conflict == {}


async def test_konflikt_nur_fuer_vom_nutzer_geaenderte_felder(tmp_path):
    fake = FakePaperless(title="Fremd", correspondent=5, modified="2026-03-06T08:00:00Z")
    err = await _fails(_sync(tmp_path, fake), _form(title="Mein Titel", asn="5"), 409)
    ev = err.edit
    assert ev is not None
    assert ev.form.title == "Mein Titel" and ev.form.asn == "5"  # Eingaben bleiben
    assert ev.form.correspondent == "Allianz"  # ungeändert: neuer Stand
    assert ev.conflict == {"title": "Fremd"}


async def test_validierung_titel_asn_datum(tmp_path):
    fake = FakePaperless()
    sync = _sync(tmp_path, fake)
    err = await _fails(sync, _form(title="  "), 422)
    assert err.edit is not None and "title" in err.edit.errors
    err = await _fails(sync, _form(asn="abc"), 422)
    assert err.edit is not None and "asn" in err.edit.errors
    err = await _fails(sync, _form(asn="-3"), 422)
    assert err.edit is not None and "asn" in err.edit.errors
    err = await _fails(sync, _form(created="31.02.2026"), 422)
    assert err.edit is not None and "created" in err.edit.errors
    assert fake.patches() == []


async def test_neue_namen_ohne_bestaetigung(tmp_path):
    fake = FakePaperless()
    err = await _fails(
        _sync(tmp_path, fake), _form(correspondent="Neu GmbH", new_tags="Steuer, auto"), 422
    )
    assert err.edit is not None and err.edit.needs_confirm_new
    assert err.edit.new_names == ["Korrespondent: Neu GmbH", "Tag: Steuer"]
    assert err.edit.form.correspondent == "Neu GmbH"
    assert fake.writes() == []


async def test_neue_namen_mit_bestaetigung_legt_an_und_patcht(tmp_path):
    fake = FakePaperless()
    await _save(
        _sync(tmp_path, fake), _form(correspondent="Neu GmbH", new_tags="Steuer"), confirm=True
    )
    posts = [(m, p, b) for m, p, b in fake.requests if m == "POST"]
    assert posts == [
        ("POST", "/api/correspondents/", {"name": "Neu GmbH", "matching_algorithm": 0}),
        ("POST", "/api/tags/", {"name": "Steuer", "matching_algorithm": 0}),
    ]
    assert fake.patches() == [{"correspondent": 101, "tags": [1, 102]}]


async def test_schreibweise_nutzt_vorhandenen_eintrag(tmp_path):
    fake = FakePaperless()
    await _save(_sync(tmp_path, fake), _form(correspondent="  allianz ", new_tags="VERSICHERUNG"))
    assert [m for m, _ in fake.writes()] == ["PATCH"]
    assert fake.patches() == [{"correspondent": 5, "tags": [1, 2]}]


async def test_asn_dublette_wird_feldfehler(tmp_path):
    fake = FakePaperless()
    fake.fail[("PATCH", "/api/documents/7/")] = httpx.Response(
        400, json={"archive_serial_number": ["Die Archivnummer 5 ist bereits vergeben."]}
    )
    err = await _fails(_sync(tmp_path, fake), _form(asn="5"), 422)
    assert err.edit is not None
    assert err.edit.errors == {"asn": "Die Archivnummer 5 ist bereits vergeben."}


async def test_doppelte_asn_legt_vorher_nichts_an(tmp_path):
    fake = FakePaperless()
    fake.taken_asn = {"5"}
    err = await _fails(_sync(tmp_path, fake), _form(asn="5", new_tags="Neu"), 422, confirm=True)
    assert err.edit is not None and "asn" in err.edit.errors
    assert fake.writes() == []  # nichts angelegt, kein PATCH


async def test_loeschen_bei_404_gilt_als_geloescht(tmp_path, monkeypatch):
    fake = FakePaperless()
    fake.fail[("GET", "/api/documents/7/")] = httpx.Response(404)
    sync = _sync(tmp_path, fake)
    called: list[int] = []
    monkeypatch.setattr(
        sync.repo, "forget_paperless_document", lambda pid: called.append(pid) or 1
    )
    assert await sync.delete_document(7, "sascha") == "#7"
    assert called == [7]


async def test_datum_nur_im_format_jjjj_mm_tt(tmp_path):
    fake = FakePaperless()
    for bad in ("2026-3-4", "20260304", "2026-03-04T10:00"):
        err = await _fails(_sync(tmp_path, fake), _form(created=bad), 422)
        assert err.edit is not None and "created" in err.edit.errors, bad
    assert fake.patches() == []


async def test_403_beim_speichern(tmp_path):
    fake = FakePaperless()
    fake.fail[("PATCH", "/api/documents/7/")] = httpx.Response(403, json={"detail": "nein"})
    err = await _fails(_sync(tmp_path, fake), _form(title="X"), 403)
    assert "Paperless-Zugang" in err.message


async def test_notiz_leer_wird_abgelehnt(tmp_path):
    fake = FakePaperless()
    sync = _sync(tmp_path, fake)
    with pytest.raises(MetadataError) as exc:
        await sync.add_note(7, "   \n", "sascha")
    assert exc.value.status == 422
    assert fake.requests == []


async def test_notiz_hinzufuegen_und_loeschen(tmp_path):
    fake = FakePaperless()
    sync = _sync(tmp_path, fake)
    await sync.add_note(7, " Hallo ", "sascha")
    await sync.delete_note(7, 55, "sascha")
    assert ("POST", "/api/documents/7/notes/", {"note": "Hallo"}) in fake.requests
    assert [(m, p) for m, p, _ in fake.requests if m == "DELETE"] == [
        ("DELETE", "/api/documents/7/notes/")
    ]


async def test_dokument_loeschen_raeumt_erst_danach_auf(tmp_path, monkeypatch):
    fake = FakePaperless()
    sync = _sync(tmp_path, fake)
    order: list[str] = []
    monkeypatch.setattr(
        sync.repo, "forget_paperless_document", lambda pid: order.append(f"forget {pid}") or 1
    )
    orig_delete = PaperlessClient.delete_document

    async def tracked(self, doc_id):
        await orig_delete(self, doc_id)
        order.append("deleted")

    monkeypatch.setattr(PaperlessClient, "delete_document", tracked)
    title = await sync.delete_document(7, "sascha")
    assert title == "Telekom Rechnung"
    assert order == ["deleted", "forget 7"]


async def test_fehler_beim_loeschen_raeumt_nicht_auf(tmp_path, monkeypatch):
    fake = FakePaperless()
    fake.fail[("DELETE", "/api/documents/7/")] = httpx.Response(500)
    sync = _sync(tmp_path, fake)
    called: list[int] = []
    monkeypatch.setattr(
        sync.repo, "forget_paperless_document", lambda pid: called.append(pid) or 1
    )
    with pytest.raises(httpx.HTTPStatusError):
        await sync.delete_document(7, "sascha")
    assert called == []


async def test_load_delete_info_mit_exportierter_rechnung(tmp_path):
    fake = FakePaperless()
    sync = _sync(tmp_path, fake)
    assert await sync.load_delete_info(7) == ("Telekom Rechnung", False)
    sync.repo.upsert_invoice(paperless_id=7, title="Telekom Rechnung", correspondent=None)
    inv = sync.repo.get_invoice_by_paperless(7)
    assert inv is not None
    assert await sync.load_delete_info(7) == ("Telekom Rechnung", False)
    sync.repo.set_sevdesk_status(inv.id, SevdeskStatus.EXPORTED, voucher_id="V1")
    assert await sync.load_delete_info(7) == ("Telekom Rechnung", True)


async def test_load_delete_info_unbekanntes_dokument(tmp_path):
    fake = FakePaperless()
    fake.fail[("GET", "/api/documents/7/")] = httpx.Response(404)
    assert await _sync(tmp_path, fake).load_delete_info(7) is None
