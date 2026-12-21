"""Web-Tests der Metadaten-Pflege (Change metadaten-pflege, Gruppe 3): Bearbeiten-Formular
(Seite und Fragment), Speichern mit 303, Konflikt 409, Feldfehler 422, Notizen und Löschen
samt Rückfrage und Schließen der Seitenleiste. Die Abläufe von ``PaperlessSync`` sind per
monkeypatch ersetzt (die Logik selbst prüfen die Tests der Sync-Schicht)."""

from __future__ import annotations

import dataclasses
import importlib
import re

import pytest
from fastapi.testclient import TestClient
from test_web import _fake_document_view, _setup_test_environment

import app.config
import app.main
from app.paperless import NoteEntry
from app.paperless_sync import (
    DocumentView,
    EditView,
    MetadataError,
    MetadataForm,
    PaperlessSync,
)

PANEL = {"X-Lector-Panel": "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    _setup_test_environment(monkeypatch, tmp_path)
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    _fake_document_view(monkeypatch)
    original = PaperlessSync.load_document_view

    async def with_notes(self, paperless_id):
        view = await original(self, paperless_id)
        if view is not None:
            view = dataclasses.replace(
                view, notes=[NoteEntry("Bezahlt per Lastschrift", "sascha", None, id=5)]
            )
        return view

    monkeypatch.setattr(PaperlessSync, "load_document_view", with_notes)
    with TestClient(app.main.app, follow_redirects=False) as c:
        yield c, app.main.app


def _form(**kw) -> MetadataForm:
    base = dict(title="Stromrechnung", created="2026-05-01", correspondent="Stadtwerke",
                document_type="Rechnung", tag_ids=[1], new_tags="", asn="")  # fmt: skip
    base.update(kw)
    return MetadataForm(**base)


def _edit_view(view: DocumentView, **kw) -> EditView:
    data = dict(
        view=view, form=_form(), orig=_form(), modified="2026-05-02T10:00:00Z",
        correspondents=["Stadtwerke", "Telekom"], document_types=["Rechnung", "Brief"],
        tags=[(1, "Steuer"), (2, "Auto")],
    )  # fmt: skip
    data.update(kw)
    return EditView(**data)


def _stub_edit(monkeypatch, **kw):
    """``load_edit_view`` liefert das Formular zur Ansicht des Stubs."""
    calls: list[int] = []

    async def fake(self, paperless_id):
        calls.append(paperless_id)
        view = await self.load_document_view(paperless_id)
        return _edit_view(view, **kw)

    monkeypatch.setattr(PaperlessSync, "load_edit_view", fake)
    return calls


def _stub(monkeypatch, name, result=None, error=None):
    calls: list[tuple] = []

    async def fake(self, *args, **kwargs):
        calls.append((args, kwargs))
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(PaperlessSync, name, fake)
    return calls


SAVE = {
    "title": "Stromrechnung Mai", "created": "2026-05-01", "correspondent": "Stadtwerke Kiel",
    "document_type": "Rechnung", "new_tags": "", "asn": "",
    "orig_title": "Stromrechnung", "orig_created": "2026-05-01",
    "orig_correspondent": "Stadtwerke", "orig_document_type": "Rechnung", "orig_asn": "",
    "modified": "2026-05-02T10:00:00Z",
}  # fmt: skip


# ---- Lesende Ansicht ---------------------------------------------------------------


def test_read_view_offers_edit_delete_and_notes_but_no_tag_controls(client):
    c, _ = client
    html = c.get("/paperless/77").text
    assert 'href="/paperless/77?edit=1"' in html
    assert 'data-panel-url="/fragment/paperless/77?edit=1"' in html
    assert 'action="/paperless/77/loeschen"' in html and "data-confirm=" in html
    assert 'action="/paperless/77/notizen"' in html
    assert 'action="/paperless/77/notizen/5/loeschen"' in html
    # Tags sind lesend: keine Eingabeelemente dafür.
    assert 'name="tag"' not in html and "new_tags" not in html
    assert "metadata-form" not in html


def test_fragment_read_view_has_same_actions_and_data_fragment_on_page(client):
    c, _ = client
    frag = c.get("/fragment/paperless/77").text
    assert 'data-panel-url="/fragment/paperless/77?edit=1"' in frag
    assert 'data-fragment="/fragment/paperless/77"' in c.get("/paperless/77").text


def test_routes_are_404_without_view(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(PaperlessSync, "view_enabled", property(lambda self: False))
    assert c.get("/paperless/77?edit=1").status_code == 404
    assert c.post("/paperless/77/metadaten", data=SAVE).status_code == 404
    assert c.post("/paperless/77/notizen", data={"text": "x"}).status_code == 404
    assert c.post("/paperless/77/notizen/5/loeschen", data={"bestaetigt": "1"}).status_code == 404
    assert c.post("/paperless/77/loeschen", data={"bestaetigt": "1"}).status_code == 404


# ---- Bearbeiten-Formular -----------------------------------------------------------


def test_edit_form_renders_fields_origin_values_and_datalists(client, monkeypatch):
    c, _ = client
    calls = _stub_edit(monkeypatch)
    for url in ("/paperless/77?edit=1", "/fragment/paperless/77?edit=1"):
        html = c.get(url).text
        assert 'id="metadata-form"' in html and 'action="/paperless/77/metadaten"' in html
        assert 'name="title" value="Stromrechnung"' in html
        assert 'name="orig_title" value="Stromrechnung"' in html
        assert 'name="modified" value="2026-05-02T10:00:00Z"' in html
        assert '<datalist id="dl-correspondents"><option value="Telekom">' in html.replace(
            '<option value="Stadtwerke"></option>', ""
        )
        assert re.search(r'name="tag" value="1" checked', html)
        assert re.search(r'name="tag" value="2" /', html)
        assert 'name="orig_tag" value="1"' in html
        assert 'data-tag-name="steuer"' in html and "data-tag-filter" in html
        assert 'name="new_tags"' in html and 'name="asn"' in html
        assert "Abbrechen" in html
        # Custom Fields und Lectors Angaben bleiben ausserhalb des Formulars lesend.
        assert 'id="edit-link"' not in html
    assert calls == [77, 77]
    # Seite im Bearbeiten-Modus: kein Live-Refresh, der Eingaben überschreiben würde.
    assert "data-fragment" not in c.get("/paperless/77?edit=1").text


def test_edit_form_unknown_document_is_404(client, monkeypatch):
    c, _ = client

    async def none(self, paperless_id):
        return None

    monkeypatch.setattr(PaperlessSync, "load_edit_view", none)
    assert c.get("/paperless/77?edit=1").status_code == 404
    assert c.get("/fragment/paperless/77?edit=1").status_code == 404


def test_edit_form_in_combined_view_keeps_back_field(client, monkeypatch):
    c, application = client
    _stub_edit(monkeypatch)
    from app.models import PaperlessLink

    repo = application.state.repo
    doc_id = _linked_document(repo, 77)
    assert repo.get_document(doc_id).paperless_link == PaperlessLink.LINKED
    html = c.get(f"/fragment/documents/{doc_id}?edit=1").text
    assert 'id="metadata-form"' in html
    assert f'name="back" value="doc:{doc_id}"' in html


def _linked_document(repo, paperless_id: int) -> int:
    from app.models import PaperlessLink

    doc_id = repo.create_document(
        original_filename="scan.pdf", source_path="/x/scan.pdf", file_hash=f"h{paperless_id}"
    )
    repo.set_paperless_link(doc_id, PaperlessLink.LINKED, paperless_id=paperless_id)
    return doc_id


# ---- Speichern ---------------------------------------------------------------------


def test_save_success_redirects_to_reading_view(client, monkeypatch):
    c, _ = client
    calls = _stub(monkeypatch, "save_metadata")
    resp = c.post("/paperless/77/metadaten", data={**SAVE, "tag": ["1", "2", "x"],
                                                    "orig_tag": ["1"]})  # fmt: skip
    assert resp.status_code == 303 and resp.headers["location"] == "/paperless/77"
    ((args, kwargs),) = calls
    assert args[0] == 77
    form, orig, modified = args[1], args[2], args[3]
    assert form.title == "Stromrechnung Mai" and form.correspondent == "Stadtwerke Kiel"
    assert form.tag_ids == [1, 2] and orig.tag_ids == [1] and orig.title == "Stromrechnung"
    assert modified == "2026-05-02T10:00:00Z"
    assert kwargs == {"confirm_new": False, "user": None}


def test_save_from_panel_and_combined_view_redirect_to_fragments(client, monkeypatch):
    c, _ = client
    _stub(monkeypatch, "save_metadata")
    resp = c.post("/paperless/77/metadaten", data=SAVE, headers=PANEL)
    assert resp.headers["location"] == "/fragment/paperless/77"
    resp = c.post("/paperless/77/metadaten", data={**SAVE, "back": "doc:9"}, headers=PANEL)
    assert resp.headers["location"] == "/fragment/documents/9"
    resp = c.post("/paperless/77/metadaten", data={**SAVE, "back": "doc:9"})
    assert resp.headers["location"] == "/documents/9"
    resp = c.post("/paperless/77/metadaten", data={**SAVE, "back": "/evil"})
    assert resp.headers["location"] == "/paperless/77"


def test_save_passes_confirmation_for_new_names(client, monkeypatch):
    c, _ = client
    calls = _stub(monkeypatch, "save_metadata")
    c.post("/paperless/77/metadaten", data={**SAVE, "neu_bestaetigt": "1"})
    assert calls[0][1]["confirm_new"] is True


def test_save_conflict_returns_409_with_form_hint_and_header(client, monkeypatch):
    c, _ = client
    _stub_edit(monkeypatch)

    async def fake_save(self, paperless_id, form, orig, modified, **kw):
        ev = _edit_view(
            await self.load_document_view(paperless_id),
            form=_form(title="Mein Titel"), orig=_form(title="Neuer Titel aus Paperless"),
            modified="2026-05-03T09:00:00Z", conflict={"title": "Neuer Titel aus Paperless"},
        )  # fmt: skip
        raise MetadataError(409, "Bitte prüfen.", ev)

    monkeypatch.setattr(PaperlessSync, "save_metadata", fake_save)
    resp = c.post("/paperless/77/metadaten", data=SAVE)
    assert resp.status_code == 409
    html = resp.text
    assert html.count("inzwischen geändert") == 1  # Abnahme: Satz stand doppelt
    assert 'name="title" value="Mein Titel"' in html  # Eingabe bleibt stehen
    assert "in Paperless jetzt: Neuer Titel aus Paperless" in html
    assert 'name="modified" value="2026-05-03T09:00:00Z"' in html
    assert resp.headers["x-lector-panel"] == "form"
    panel = c.post("/paperless/77/metadaten", data=SAVE, headers=PANEL)
    assert panel.status_code == 409 and "<html" not in panel.text  # Fragment, keine Seite


def test_save_field_errors_return_422_with_message_at_field(client, monkeypatch):
    c, _ = client
    ev_errors = {"title": "Der Titel darf nicht leer sein.", "asn": "Archivnummer schon vergeben."}

    async def fake_save(self, paperless_id, form, orig, modified, **kw):
        ev = _edit_view(await self.load_document_view(paperless_id), form=form, errors=ev_errors)
        raise MetadataError(422, "Bitte Eingaben prüfen.", ev)

    monkeypatch.setattr(PaperlessSync, "save_metadata", fake_save)
    resp = c.post("/paperless/77/metadaten", data={**SAVE, "title": "", "asn": "12"})
    assert resp.status_code == 422
    assert 'id="err-title"' in resp.text and "Der Titel darf nicht leer sein." in resp.text
    assert 'id="err-asn"' in resp.text and "schon vergeben" in resp.text
    assert 'name="asn" value="12"' in resp.text


def test_save_needs_confirmation_lists_new_names_with_checkbox(client, monkeypatch):
    c, _ = client

    async def fake_save(self, paperless_id, form, orig, modified, **kw):
        ev = _edit_view(
            await self.load_document_view(paperless_id), form=form,
            new_names=["Korrespondent: Stadtwerke Kiel", "Tag: Neu"], needs_confirm_new=True,
        )  # fmt: skip
        raise MetadataError(422, "Neue Einträge bestätigen.", ev)

    monkeypatch.setattr(PaperlessSync, "save_metadata", fake_save)
    html = c.post("/paperless/77/metadaten", data=SAVE).text
    assert "Korrespondent: Stadtwerke Kiel" in html and "Tag: Neu" in html
    assert 'name="neu_bestaetigt" value="1"' in html


def test_save_forbidden_without_own_form_reloads_form_with_inputs(client, monkeypatch):
    c, _ = client
    _stub_edit(monkeypatch)
    _stub(
        monkeypatch,
        "save_metadata",
        error=MetadataError(403, "Lectors Paperless-Zugang darf das nicht."),
    )
    resp = c.post("/paperless/77/metadaten", data=SAVE)
    assert resp.status_code == 403
    assert "Lectors Paperless-Zugang darf das nicht." in resp.text
    assert 'name="title" value="Stromrechnung Mai"' in resp.text


# ---- Notizen -----------------------------------------------------------------------


def test_add_note_redirects_and_empty_note_shows_error(client, monkeypatch):
    c, _ = client
    calls = _stub(monkeypatch, "add_note")
    resp = c.post("/paperless/77/notizen", data={"text": "Bezahlt"}, headers=PANEL)
    assert resp.status_code == 303 and resp.headers["location"] == "/fragment/paperless/77"
    assert calls[0][0] == (77, "Bezahlt", None)
    _stub(monkeypatch, "add_note", error=MetadataError(422, "Die Notiz ist leer."))
    resp = c.post("/paperless/77/notizen", data={"text": "  "})
    assert resp.status_code == 422 and "Die Notiz ist leer." in resp.text
    assert resp.headers["x-lector-panel"] == "form"


def test_delete_note_asks_first_then_deletes(client, monkeypatch):
    c, _ = client
    calls = _stub(monkeypatch, "delete_note")
    resp = c.post("/paperless/77/notizen/5/loeschen", headers=PANEL)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/fragment/paperless/77?frage=notiz-5"
    assert calls == []
    ask = c.get("/fragment/paperless/77?frage=notiz-5").text
    assert 'id="note-delete-ask"' in ask and "Bezahlt per Lastschrift" in ask
    assert 'name="bestaetigt" value="1"' in ask
    resp = c.post("/paperless/77/notizen/5/loeschen", data={"bestaetigt": "1"})
    assert resp.status_code == 303 and resp.headers["location"] == "/paperless/77"
    assert calls[0][0] == (77, 5, None)


def test_delete_note_forbidden_shows_message(client, monkeypatch):
    c, _ = client
    _stub(
        monkeypatch,
        "delete_note",
        error=MetadataError(403, "Lectors Paperless-Zugang darf das nicht."),
    )
    resp = c.post("/paperless/77/notizen/5/loeschen", data={"bestaetigt": "1"})
    assert resp.status_code == 403 and "darf das nicht" in resp.text


# ---- Löschen -----------------------------------------------------------------------


def test_delete_asks_with_title_trash_hint_and_export_note(client, monkeypatch):
    c, _ = client
    calls = _stub(monkeypatch, "delete_document", result="Fehlscan")
    resp = c.post("/paperless/77/loeschen")
    assert resp.status_code == 303 and resp.headers["location"] == "/paperless/77?frage=loeschen"
    assert calls == []
    _stub(monkeypatch, "load_delete_info", result=("Fehlscan Mai", True))
    html = c.get("/paperless/77?frage=loeschen").text
    assert "„Fehlscan Mai“ löschen?" in html and "Papierkorb" in html
    assert "nach SevDesk exportiert" in html
    _stub(monkeypatch, "load_delete_info", result=("Fehlscan Mai", False))
    assert "nach SevDesk exportiert" not in c.get("/paperless/77?frage=loeschen").text


def test_delete_confirmed_closes_panel_or_redirects(client, monkeypatch):
    c, _ = client
    calls = _stub(monkeypatch, "delete_document", result="Fehlscan")
    resp = c.post("/paperless/77/loeschen", data={"bestaetigt": "1"}, headers=PANEL)
    assert resp.status_code == 200 and resp.headers["x-lector-panel"] == "closed"
    resp = c.post("/paperless/77/loeschen", data={"bestaetigt": "1"})
    assert resp.status_code == 303 and resp.headers["location"] == "/archiv"
    resp = c.post("/paperless/77/loeschen", data={"bestaetigt": "1", "back": "doc:9"})
    assert resp.headers["location"] == "/documents/9"
    assert [x[0] for x in calls] == [(77, None)] * 3


def test_delete_failure_is_not_reported_as_success(client, monkeypatch):
    import httpx

    c, _ = client
    _stub(monkeypatch, "delete_document", error=httpx.ConnectError("weg"))
    resp = c.post("/paperless/77/loeschen", data={"bestaetigt": "1"}, headers=PANEL)
    assert resp.status_code == 503 or resp.status_code >= 500
    assert "closed" not in resp.headers.get("x-lector-panel", "")
    _stub(
        monkeypatch,
        "delete_document",
        error=MetadataError(403, "Lectors Paperless-Zugang darf das nicht."),
    )
    resp = c.post("/paperless/77/loeschen", data={"bestaetigt": "1"})
    assert resp.status_code == 403 and "darf das nicht" in resp.text
