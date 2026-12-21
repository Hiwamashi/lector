"""Paperless-Endpunkte der App-Schnittstelle (Change app-schnittstelle-alltag, Gruppe 2):
Archiv, Stammdaten, Dokumentansicht, Dateien, Metadaten-PATCH, Notizen, Löschen und Empfänger.
Paperless ist durch `httpx.MockTransport` (`FakePaperless`) ersetzt, die Fachlogik von
`PaperlessSync` läuft echt; nur die Empfänger-Abläufe (Auswahlfeld) sind gestubbt."""

from __future__ import annotations

import httpx
import pytest
from test_metadaten_pflege import BASE, MOD, FakePaperless
from test_web_auth import _api_login as _api_token
from test_web_auth import _make_client

from app.models import DocStatus, RecipientCache, RecipientRow, RecipientStatus, RecipientSuggestion
from app.paperless import PaperlessClient
from app.paperless_sync import PaperlessSync

ORIG_JSON = {
    "title": "Telekom Rechnung",
    "created": "2026-03-04",
    "correspondent": "Telekom",
    "document_type": "Rechnung",
    "tag_ids": [1],
    "asn": None,
}


class Fake(FakePaperless):
    """Ergänzt die Suche, Vorschau und einen Ausfall um das Verhalten des Metadaten-Fakes."""

    def __init__(self, **doc):
        super().__init__(**doc)
        self.searches: list[dict[str, str]] = []
        self.preview = (b"%PDF-1.4 test", "application/pdf")
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("nicht erreichbar")
        p, m = request.url.path, request.method
        if (
            p == "/api/documents/"
            and m == "GET"
            and "archive_serial_number" not in request.url.params
        ):
            self.searches.append(dict(request.url.params))
            return httpx.Response(200, json={"count": 120, "next": None, "results": [self.doc]})
        if p == "/api/documents/7/preview/":
            body, content_type = self.preview
            return httpx.Response(200, content=body, headers={"Content-Type": content_type})
        return super().__call__(request)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _anbinden(application, fake: Fake) -> None:
    def make() -> PaperlessClient:
        client = PaperlessClient(BASE, "token")
        client._client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(fake))
        return client

    application.state.sync._paperless = make


@pytest.fixture
def env(tmp_path, monkeypatch):
    """AUTH_MODE=oidc mit Zugangsschlüssel, Dokumentansicht an, Paperless als Fake."""
    monkeypatch.setattr(PaperlessSync, "view_enabled", property(lambda self: True))
    with _make_client(tmp_path, monkeypatch) as (c, application):
        fake = Fake()
        _anbinden(application, fake)
        c.headers.update(_bearer(_api_token(c)))
        yield c, application, fake


@pytest.fixture
def aus(tmp_path, monkeypatch):
    """AUTH_MODE=oidc mit Zugangsschlüssel, aber ohne eingerichtete Bereiche."""
    with _make_client(tmp_path, monkeypatch) as (c, application):
        c.headers.update(_bearer(_api_token(c)))
        yield c, application


@pytest.fixture
def anon(tmp_path, monkeypatch):
    monkeypatch.setattr(PaperlessSync, "view_enabled", property(lambda self: True))
    with _make_client(tmp_path, monkeypatch) as pair:
        yield pair


def _fehler(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    error = resp.json()["error"]
    assert error["code"] == code
    return error


ROUTEN = [
    ("get", "/api/v1/archive", None),
    ("get", "/api/v1/masterdata", None),
    ("get", "/api/v1/paperless/7", None),
    ("get", "/api/v1/paperless/7/file", None),
    ("get", "/api/v1/documents/1/original", None),
    ("patch", "/api/v1/paperless/7", {"orig": {}}),
    ("post", "/api/v1/paperless/7/notes", {"text": "x"}),
    ("delete", "/api/v1/paperless/7/notes/5", None),
    ("delete", "/api/v1/paperless/7", None),
    ("put", "/api/v1/paperless/7/recipient", {"recipient": None}),
    ("post", "/api/v1/paperless/7/recipient/suggestion", None),
    ("get", "/api/v1/recipients", None),
]


# ---- 401 und feature_disabled -----------------------------------------------------------


@pytest.mark.parametrize(("methode", "pfad", "body"), ROUTEN)
def test_ohne_sitzung_401(anon, methode, pfad, body):
    c, _ = anon
    resp = getattr(c, methode)(pfad, **({"json": body} if body is not None else {}))
    assert resp.status_code == 401


def test_mit_bearer_ohne_cookie_zugriff(env):
    c, _, _ = env
    assert not c.cookies
    assert c.get("/api/v1/masterdata").status_code == 200


@pytest.mark.parametrize(("methode", "pfad", "body"), [r for r in ROUTEN if "original" not in r[1]])
def test_abgeschalteter_bereich_404_feature_disabled(aus, methode, pfad, body):
    c, _ = aus
    resp = getattr(c, methode)(pfad, **({"json": body} if body is not None else {}))
    _fehler(resp, 404, "feature_disabled")


def test_original_braucht_keinen_bereich(aus):
    c, _ = aus
    _fehler(c.get("/api/v1/documents/1/original"), 404, "not_found")


def test_suggestion_ohne_ki_ist_feature_disabled(env, monkeypatch):
    c, _, _ = env
    monkeypatch.setattr(PaperlessSync, "recipient_enabled", property(lambda self: True))
    _fehler(c.post("/api/v1/paperless/7/recipient/suggestion"), 404, "feature_disabled")


# ---- 2.1 Archiv und Stammdaten ----------------------------------------------------------


def test_archiv_liefert_zeilen_und_wirksame_filter(env):
    c, application, fake = env
    doc_id = application.state.repo.create_document(original_filename="a.pdf", source_path="/x")
    application.state.repo.update_document(doc_id, paperless_id=7)
    resp = c.get(
        "/api/v1/archive",
        params={
            "q": " Telekom ",
            "correspondent": "4",
            "document_type": "abc",
            "tag": ["1", "x"],
            "from": "2026-01-01",
            "to": "2026-13-40",
            "sort": "unsinn",
            "page": "2",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["rows"] == [
        {
            "paperless_id": 7,
            "title": "Telekom Rechnung",
            "correspondent": "Telekom",
            "document_type": "Rechnung",
            "tags": ["Auto"],
            "document_date": "2026-03-04",
            "lector_document_id": doc_id,
        }
    ]
    assert (data["count"], data["page"], data["total_pages"]) == (120, 2, 3)
    assert data["filters"] == {
        "q": "Telekom",
        "correspondent": 4,
        "document_type": None,
        "tag_ids": [1],
        "from": "2026-01-01",
        "to": None,
        "sort": "-created",
    }
    params = fake.searches[-1]
    assert params["query"] == "Telekom"
    assert params["tags__id__all"] == "1"
    assert params["created__date__gte"] == "2026-01-01"
    assert "created__date__lte" not in params


def test_archiv_unbekannter_korrespondent_ist_kein_filter(env):
    c, _, fake = env
    data = c.get("/api/v1/archive", params={"correspondent": "999"}).json()
    assert data["filters"]["correspondent"] is None
    assert "correspondent__id__in" not in fake.searches[-1]


def test_stammdaten_nach_namen_sortiert(env):
    c, _, _ = env
    assert c.get("/api/v1/masterdata").json() == {
        "correspondents": [{"id": 5, "name": "Allianz"}, {"id": 4, "name": "Telekom"}],
        "document_types": [{"id": 3, "name": "Rechnung"}],
        "tags": [{"id": 1, "name": "Auto"}, {"id": 2, "name": "Versicherung"}],
    }


def test_paperless_ausfall_ist_502(env):
    c, _, fake = env
    fake.down = True
    for pfad in ("/api/v1/archive", "/api/v1/masterdata", "/api/v1/paperless/7"):
        _fehler(c.get(pfad), 502, "paperless_unavailable")


# ---- 2.2 Dokumentansicht und Dateien ----------------------------------------------------


def test_dokumentansicht_mit_stand_und_rechnung(env):
    c, application, fake = env
    fake.doc["notes"] = [
        {"id": 5, "note": "Bezahlt", "user": None, "created": "2026-03-05T10:00:00+01:00"}
    ]
    invoice_id = application.state.repo.upsert_invoice(
        paperless_id=7, title="Telekom Rechnung", correspondent="Telekom"
    )
    resp = c.get("/api/v1/paperless/7")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["paperless_id"] == 7
    assert data["title"] == "Telekom Rechnung"
    assert (data["correspondent"], data["document_type"]) == ("Telekom", "Rechnung")
    assert (data["created"], data["added"]) == ("2026-03-04", None)
    assert data["tags"] == ["Auto"]
    assert data["modified"] == MOD
    assert data["metadata"] == ORIG_JSON
    assert data["invoice_id"] == invoice_id
    assert data["lector_document_id"] is None
    assert data["recipient"] == {"field_present": False, "options": [], "current": None}
    assert data["notes"] == [
        {"id": 5, "text": "Bezahlt", "author": None, "created": "2026-03-05T09:00:00Z"}
    ]


def test_unbekanntes_dokument_404(env):
    c, _, _ = env
    for pfad in ("/api/v1/paperless/8", "/api/v1/paperless/0", f"/api/v1/paperless/{2**63}"):
        _fehler(c.get(pfad), 404, "not_found")


def test_vorschau_pdf_mit_schutzheadern(env):
    c, _, _ = env
    resp = c.get("/api/v1/paperless/7/file")
    assert resp.status_code == 200
    assert resp.content == b"%PDF-1.4 test"
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"].startswith("inline;")
    assert "filename*=UTF-8''dokument-7.pdf" in resp.headers["content-disposition"]
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "private, no-store"
    assert "x-frame-options" in resp.headers and "content-security-policy" in resp.headers


def test_vorschau_html_wird_nicht_ausgeliefert(env):
    c, _, fake = env
    fake.preview = (b"<script>alert(1)</script>", "text/html")
    _fehler(c.get("/api/v1/paperless/7/file"), 415, "unsupported_type")


def test_vorschau_unbekanntes_dokument_404(env):
    c, _, _ = env
    _fehler(c.get("/api/v1/paperless/8/file"), 404, "not_found")


def _original(application, name, inhalt, *, status=DocStatus.DONE, ordner="processed", **felder):
    settings = application.state.settings
    folder = settings.processed_dir if ordner == "processed" else settings.error_dir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(inhalt)
    repo = application.state.repo
    doc_id = repo.create_document(original_filename=name, source_path=f"/eingang/{name}")
    repo.update_document(doc_id, status=status, original_path=str(path), **felder)
    return doc_id


def test_original_pdf_inline_mit_dateiname(env):
    c, application, _ = env
    doc_id = _original(application, "Brief ä.pdf", b"%PDF-1.4 original")
    resp = c.get(f"/api/v1/documents/{doc_id}/original")
    assert resp.status_code == 200
    assert resp.content == b"%PDF-1.4 original"
    assert resp.headers["content-type"] == "application/pdf"
    disposition = resp.headers["content-disposition"]
    assert disposition.startswith("inline;")
    assert "filename*=UTF-8''Brief%20%C3%A4.pdf" in disposition
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "private, no-store"


def test_original_xml_ist_download(env):
    c, application, _ = env
    doc_id = _original(application, "rechnung.xml", b"<Invoice/>")
    resp = c.get(f"/api/v1/documents/{doc_id}/original")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/xml")
    assert resp.headers["content-disposition"].startswith("attachment;")


def test_original_fehlt_oder_ausserhalb_der_ordner(env, tmp_path):
    c, application, _ = env
    doc_id = _original(application, "weg.pdf", b"x")
    (application.state.settings.processed_dir / "weg.pdf").unlink()
    _fehler(c.get(f"/api/v1/documents/{doc_id}/original"), 404, "original_missing")
    fremd = tmp_path / "fremd.pdf"
    fremd.write_bytes(b"geheim")
    repo = application.state.repo
    other = repo.create_document(original_filename="fremd.pdf", source_path="/e/fremd.pdf")
    repo.update_document(other, status=DocStatus.DONE, original_path=str(fremd))
    _fehler(c.get(f"/api/v1/documents/{other}/original"), 404, "original_missing")
    _fehler(c.get("/api/v1/documents/9999/original"), 404, "not_found")


# ---- 2.3 Metadaten-PATCH ----------------------------------------------------------------


def _patch(c, changes, **extra):
    body = {"modified": MOD, "orig": ORIG_JSON, "changes": changes, **extra}
    return c.patch("/api/v1/paperless/7", json=body)


def test_patch_sendet_nur_geaenderte_felder_und_liefert_neue_ansicht(env):
    c, _, fake = env
    resp = _patch(c, {"title": "Neuer Titel", "asn": 42})
    assert resp.status_code == 200, resp.text
    assert fake.patches() == [{"title": "Neuer Titel", "archive_serial_number": 42}]
    data = resp.json()
    assert data["title"] == "Neuer Titel"
    assert data["metadata"]["asn"] == 42


def test_patch_fehlendes_feld_gilt_als_unveraendert(env):
    c, _, fake = env
    assert _patch(c, {}).status_code == 200
    assert fake.patches() == []
    assert _patch(c, {"correspondent": "Allianz"}).status_code == 200
    assert fake.patches() == [{"correspondent": 5}]


def test_patch_null_leert_das_feld(env):
    c, _, fake = env
    assert _patch(c, {"correspondent": None, "document_type": None}).status_code == 200
    assert fake.patches() == [{"correspondent": None, "document_type": None}]


def test_patch_konflikt_nennt_aktuellen_stand_und_felder(env):
    c, _, fake = env
    fake.doc.update({"title": "Fremd", "modified": "2026-03-06T08:00:00Z"})
    resp = _patch(c, {"title": "Neuer Titel", "asn": 5})
    error = _fehler(resp, 409, "conflict")
    details = error["details"]
    assert details["current"]["title"] == "Fremd"
    assert details["current"]["modified"] == "2026-03-06T08:00:00Z"
    assert details["current"]["metadata"]["title"] == "Fremd"
    assert details["conflict"] == {"title": "Fremd"}
    assert details["form"]["title"] == "Neuer Titel"
    assert details["form"]["asn"] == 5
    assert fake.patches() == []


def test_patch_neue_namen_brauchen_bestaetigung(env):
    c, _, fake = env
    error = _fehler(_patch(c, {"new_tags": ["Haushalt"]}), 422, "needs_confirmation")
    assert error["details"] == {"new_names": ["Tag: Haushalt"]}
    assert fake.writes() == []
    resp = _patch(c, {"new_tags": ["Haushalt"]}, confirm_new=True)
    assert resp.status_code == 200, resp.text
    assert ("POST", "/api/tags/") in fake.writes()
    assert fake.patches() == [{"tags": [1, 101]}]


def test_patch_feldfehler_je_feld(env):
    c, _, fake = env
    fields = _fehler(_patch(c, {"title": "", "asn": -1}), 422, "invalid")["details"]["fields"]
    assert set(fields) == {"title", "asn"}
    fields = _fehler(_patch(c, {"created": "gestern"}), 422, "invalid")["details"]["fields"]
    assert set(fields) == {"created"}
    fields = _fehler(_patch(c, {"new_tags": ["a,b"]}), 422, "invalid")["details"]["fields"]
    assert set(fields) == {"tags"}
    assert fake.writes() == []


def test_patch_unbekanntes_feld_ist_invalid_request(env):
    c, _, _ = env
    _fehler(_patch(c, {"farbe": "rot"}), 422, "invalid_request")


def test_patch_unvollstaendiges_orig_ist_invalid_request(env):
    c, _, fake = env
    orig = {k: v for k, v in ORIG_JSON.items() if k not in ("title", "asn")}
    body = {"modified": MOD, "orig": orig, "changes": {"title": "Neu"}}
    error = _fehler(c.patch("/api/v1/paperless/7", json=body), 422, "invalid_request")
    assert sorted(error["details"]["missing"]) == ["asn", "title"]
    assert fake.writes() == [] and fake.patches() == []
    # new_tags darf in orig fehlen
    assert _patch(c, {}).status_code == 200


def test_patch_unbekanntes_dokument_mit_ungueltiger_eingabe_404(env):
    c, _, _ = env
    body = {"modified": MOD, "orig": ORIG_JSON, "changes": {"title": ""}}
    _fehler(c.patch("/api/v1/paperless/8", json=body), 404, "not_found")


def test_patch_paperless_verweigert_403(env):
    c, _, fake = env
    fake.fail[("PATCH", "/api/documents/7/")] = httpx.Response(403)
    _fehler(_patch(c, {"title": "Neu"}), 403, "paperless_forbidden")


def test_patch_unbekanntes_dokument_404(env):
    c, _, _ = env
    body = {"modified": MOD, "orig": ORIG_JSON, "changes": {"title": "Neu"}}
    _fehler(c.patch("/api/v1/paperless/8", json=body), 404, "not_found")


def test_patch_loest_paperless_ereignis_aus(env):
    c, application, _ = env
    token = []
    application.state.repo._notifier = token.append
    assert _patch(c, {"title": "Neuer Titel"}).status_code == 200
    assert "pl:7" in token


# ---- 2.4 Notizen und Löschen ------------------------------------------------------------


def test_notiz_anlegen_liefert_ansicht(env):
    c, _, fake = env
    fake.doc["notes"] = [{"id": 6, "note": "Neu", "user": None, "created": None}]
    resp = c.post("/api/v1/paperless/7/notes", json={"text": "  Neu  "})
    assert resp.status_code == 201, resp.text
    assert ("POST", "/api/documents/7/notes/") in fake.writes()
    assert [m for m, p, b in fake.requests if m == "POST"] == ["POST"]
    assert [b for m, p, b in fake.requests if m == "POST"] == [{"note": "Neu"}]
    assert resp.json()["notes"][0]["id"] == 6


def test_leere_notiz_ist_422(env):
    c, _, fake = env
    error = _fehler(c.post("/api/v1/paperless/7/notes", json={"text": "   "}), 422, "invalid")
    assert set(error["details"]["fields"]) == {"text"}
    assert fake.writes() == []


def test_notiz_loeschen(env):
    c, _, fake = env
    resp = c.delete("/api/v1/paperless/7/notes/5")
    assert resp.status_code == 204 and resp.content == b""
    assert ("DELETE", "/api/documents/7/notes/") in fake.writes()


def test_notiz_ohne_recht_403(env):
    c, _, fake = env
    fake.fail[("DELETE", "/api/documents/7/notes/")] = httpx.Response(403)
    _fehler(c.delete("/api/v1/paperless/7/notes/5"), 403, "paperless_forbidden")
    fake.fail[("POST", "/api/documents/7/notes/")] = httpx.Response(403)
    _fehler(c.post("/api/v1/paperless/7/notes", json={"text": "x"}), 403, "paperless_forbidden")


def test_notiz_bei_unbekanntem_dokument_404(env):
    c, _, _ = env
    _fehler(c.post("/api/v1/paperless/8/notes", json={"text": "x"}), 404, "not_found")
    _fehler(c.delete("/api/v1/paperless/8/notes/5"), 404, "not_found")


def test_dokument_loeschen_raeumt_bezuege_ab(env):
    c, application, fake = env
    repo = application.state.repo
    repo.upsert_invoice(paperless_id=7, title="Telekom", correspondent="Telekom")
    assert repo.get_invoice_by_paperless(7) is not None
    resp = c.delete("/api/v1/paperless/7")
    assert resp.status_code == 204 and resp.content == b""
    assert ("DELETE", "/api/documents/7/") in fake.writes()
    assert repo.get_invoice_by_paperless(7) is None


def test_dokument_loeschen_ohne_recht_403_und_schon_weg_204(env):
    c, application, fake = env
    fake.fail[("DELETE", "/api/documents/7/")] = httpx.Response(403)
    _fehler(c.delete("/api/v1/paperless/7"), 403, "paperless_forbidden")
    assert c.delete("/api/v1/paperless/8").status_code == 204


# ---- 2.5 Empfänger ----------------------------------------------------------------------


@pytest.fixture
def empfaenger(env, monkeypatch):
    monkeypatch.setattr(PaperlessSync, "recipient_enabled", property(lambda self: True))
    monkeypatch.setattr(PaperlessSync, "recipient_llm_enabled", property(lambda self: True))
    return env


def test_empfaengerliste(empfaenger, monkeypatch):
    c, _, _ = empfaenger
    from datetime import UTC, datetime

    aufrufe = []

    async def fake_context(self, page, q, missing, *, doc=None):
        aufrufe.append((page, q, missing))
        cache = RecipientCache(
            paperless_id=7,
            suggested_label="Familie",
            confidence=0.8,
            reasoning="Anrede",
            status=RecipientStatus.SUGGESTED,
        )
        rows = [
            RecipientRow(7, "Telekom", "Telekom", datetime(2026, 3, 4, tzinfo=UTC), None, cache),
            RecipientRow(8, "Allianz", None, None, "Büro"),
        ]
        return {
            "rows": rows,
            "options": ["Familie", "Büro"],
            "field_present": True,
            "count": 2,
            "page": 3,
            "total_pages": 3,
        }

    monkeypatch.setattr(PaperlessSync, "recipient_list_context", fake_context)
    resp = c.get("/api/v1/recipients", params={"q": " tel ", "missing": "true", "page": 3})
    assert resp.status_code == 200, resp.text
    assert aufrufe == [(3, "tel", True)]
    data = resp.json()
    assert data["options"] == ["Familie", "Büro"] and data["field_present"] is True
    assert (data["count"], data["page"], data["total_pages"]) == (2, 3, 3)
    assert data["rows"][0] == {
        "paperless_id": 7,
        "title": "Telekom",
        "correspondent": "Telekom",
        "document_date": "2026-03-04",
        "current_recipient": None,
        "suggestion": {
            "label": "Familie",
            "confidence": 0.8,
            "reasoning": "Anrede",
            "status": "suggested",
        },
    }
    assert data["rows"][1]["current_recipient"] == "Büro"
    assert data["rows"][1]["suggestion"] is None
    _fehler(c.get("/api/v1/recipients", params={"page": 0}), 422, "invalid_request")


def test_empfaenger_setzen_und_entfernen(empfaenger, monkeypatch):
    c, _, _ = empfaenger
    aufrufe = []

    async def fake_set(self, paperless_id, label):
        aufrufe.append((paperless_id, label))
        return label != "Unbekannt"

    monkeypatch.setattr(PaperlessSync, "set_recipient", fake_set)
    resp = c.put("/api/v1/paperless/7/recipient", json={"recipient": " Familie "})
    assert resp.status_code == 200
    assert resp.json() == {"paperless_id": 7, "recipient": "Familie"}
    resp = c.put("/api/v1/paperless/7/recipient", json={"recipient": None})
    assert resp.json() == {"paperless_id": 7, "recipient": None}
    assert aufrufe == [(7, "Familie"), (7, None)]
    _fehler(
        c.put("/api/v1/paperless/7/recipient", json={"recipient": "Unbekannt"}),
        422,
        "invalid_recipient",
    )


def test_empfaenger_setzen_bei_unbekanntem_dokument_404(empfaenger, monkeypatch):
    c, _, _ = empfaenger

    async def fake_set(self, paperless_id, label):
        raise httpx.HTTPStatusError(
            "nicht gefunden",
            request=httpx.Request("PATCH", BASE),
            response=httpx.Response(404),
        )

    monkeypatch.setattr(PaperlessSync, "set_recipient", fake_set)
    _fehler(c.put("/api/v1/paperless/8/recipient", json={"recipient": "Familie"}), 404, "not_found")


def test_empfaenger_vorschlag(empfaenger, monkeypatch):
    c, _, _ = empfaenger
    ergebnisse = [RecipientSuggestion("Familie", 0.9, "Anrede", 0.1), None]

    async def fake_suggest(self, paperless_id):
        return ergebnisse.pop(0)

    monkeypatch.setattr(PaperlessSync, "suggest_recipient", fake_suggest)
    resp = c.post("/api/v1/paperless/7/recipient/suggestion")
    assert resp.status_code == 200
    assert resp.json() == {
        "suggestion": {
            "label": "Familie",
            "confidence": 0.9,
            "reasoning": "Anrede",
            "it_probability": 0.1,
        }
    }
    assert c.post("/api/v1/paperless/7/recipient/suggestion").json() == {"suggestion": None}
