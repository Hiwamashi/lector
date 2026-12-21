"""Grundlagen der App-Schnittstelle (Change app-schnittstelle-alltag, Gruppe 1): Fehlerformat mit
`details`, Paperless-Ausfall als JSON, Funktionsauskunft samt Bereichs-Abhängigkeiten,
ausgelagerte Datei- und Kontexthilfen und das Ereignis `pl:<id>`."""

from __future__ import annotations

import httpx
import pytest
from fastapi import APIRouter, Depends
from test_metadaten_pflege import MOD, ORIG, FakePaperless, _form, _sync
from test_web_auth import _make_client

from app import api, dateiauslieferung
from app.invoice_overview import overview_context
from app.paperless_sync import PaperlessSync
from app.repository import Repository


@pytest.fixture
def plain(tmp_path, monkeypatch):
    """AUTH_MODE=none: ohne Anmeldung, die Routen selbst stehen im Vordergrund."""
    with _make_client(tmp_path, monkeypatch, mode="none") as pair:
        yield pair


def _probe_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/v1/_probe/details")
    async def details():
        raise api.ApiError(409, "conflict", "Konflikt.", {"fields": {"title": "x"}})

    @router.get("/api/v1/_probe/ohne-details")
    async def ohne_details():
        raise api.ApiError(404, "not_found", "Nicht gefunden.")

    @router.get("/api/v1/_probe/paperless")
    async def paperless():
        raise httpx.ConnectError("nicht erreichbar")

    @router.get("/_probe/paperless")
    async def paperless_web():
        raise httpx.ConnectError("nicht erreichbar")

    for name in ("archive", "invoices", "recipients", "recipient_suggestions", "sevdesk"):
        dep = getattr(api, f"require_{name}")

        @router.get(f"/api/v1/_probe/feature/{name}", dependencies=[Depends(dep)])
        async def feature():
            return {"ok": True}

    return router


# ---- 1.1 Fehlerformat ----------------------------------------------------------------


def test_fehler_mit_details_traegt_das_objekt(plain):
    c, application = plain
    application.include_router(_probe_router())
    resp = c.get("/api/v1/_probe/details")
    assert resp.status_code == 409
    assert resp.json() == {
        "error": {
            "code": "conflict",
            "message": "Konflikt.",
            "details": {"fields": {"title": "x"}},
        }
    }


def test_fehler_ohne_details_bleibt_unveraendert(plain):
    c, application = plain
    application.include_router(_probe_router())
    resp = c.get("/api/v1/_probe/ohne-details")
    assert resp.json() == {"error": {"code": "not_found", "message": "Nicht gefunden."}}


def test_paperless_ausfall_unter_api_ist_json_502(plain):
    c, application = plain
    application.include_router(_probe_router())
    resp = c.get("/api/v1/_probe/paperless")
    assert resp.status_code == 502
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["error"]["code"] == "paperless_unavailable"


def test_paperless_ausfall_im_web_bleibt_html_503(plain):
    c, application = plain
    application.include_router(_probe_router())
    resp = c.get("/_probe/paperless")
    assert resp.status_code == 503
    assert "text/html" in resp.headers["content-type"]


# ---- 1.2 Funktionsauskunft -----------------------------------------------------------

_FLAGS = {
    "archive": "view_enabled",
    "invoices": "enabled",
    "recipients": "recipient_enabled",
    "recipient_suggestions": "recipient_llm_enabled",
    "sevdesk": "sevdesk_enabled",
}


def _setze(monkeypatch, **werte: bool) -> None:
    for name, wert in werte.items():
        monkeypatch.setattr(PaperlessSync, _FLAGS[name], property(lambda self, w=wert: w))


def test_features_alle_aus_und_alle_an(plain, monkeypatch):
    c, _ = plain
    _setze(monkeypatch, **{n: False for n in _FLAGS})
    assert c.get("/api/v1/features").json() == {n: False for n in _FLAGS}
    _setze(monkeypatch, **{n: True for n in _FLAGS})
    assert c.get("/api/v1/features").json() == {n: True for n in _FLAGS}


def test_features_einzeln_und_abhaengigkeit_je_bereich(plain, monkeypatch):
    c, application = plain
    application.include_router(_probe_router())
    for aktiv in _FLAGS:
        _setze(monkeypatch, **{n: n == aktiv for n in _FLAGS})
        assert c.get("/api/v1/features").json() == {n: n == aktiv for n in _FLAGS}
        for name in _FLAGS:
            resp = c.get(f"/api/v1/_probe/feature/{name}")
            if name == aktiv:
                assert resp.status_code == 200
            else:
                assert resp.status_code == 404
                assert resp.json()["error"]["code"] == "feature_disabled"


def test_features_braucht_sitzung(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch) as (c, _):
        assert c.get("/api/v1/features").status_code == 401


# ---- 1.3 Dateihilfen -----------------------------------------------------------------


def test_dateihilfen_liegen_im_eigenen_modul_und_main_nutzt_sie(plain):
    _, application = plain
    import app.main as main

    assert main._locate_original_sync is dateiauslieferung._locate_original_sync
    assert main._PREVIEW_HEADERS is dateiauslieferung._PREVIEW_HEADERS
    assert main._attachment_disposition is dateiauslieferung._attachment_disposition
    disp = dateiauslieferung._attachment_disposition("Rechnung ä.xml")
    assert disp.startswith('attachment; filename="Rechnung_.xml"')
    assert "filename*=UTF-8''Rechnung%20%C3%A4.xml" in disp
    assert dateiauslieferung._PREVIEW_TYPE_RE.fullmatch("application/pdf")
    assert not dateiauslieferung._PREVIEW_TYPE_RE.fullmatch("text/html")


# ---- 1.4 Kontextaufbauten ------------------------------------------------------------


def test_overview_context_ohne_request(plain):
    _, application = plain
    ctx = overview_context(
        application.state.repo,
        application.state.settings,
        application.state.sync,
        sevdesk=None, q=None, ctx=None, open_=None, dup=None, review=None, sort=None, dir=None,
    )  # fmt: skip
    assert ctx["rows"] == []
    assert ctx["sort"] == {"key": "date", "dir": "desc"}
    assert ctx["filtered"] is False
    assert ctx["current_doc"] is None


def test_overview_context_filter_und_sortierung(plain):
    _, application = plain
    ctx = overview_context(
        application.state.repo,
        application.state.settings,
        application.state.sync,
        sevdesk="unbekannt", q="abc", ctx="it", open_="1", dup=None, review=None,
        sort="date", dir="asc", doc=5,
    )  # fmt: skip
    assert ctx["filters"] == {
        "q": "abc", "sevdesk": "unbekannt", "ctx": "it", "open": "1", "dup": "", "review": ""
    }  # fmt: skip
    assert ctx["sort"] == {"key": "date", "dir": "asc"}
    assert ctx["filtered"] is True
    assert ctx["current_doc"] == 5


async def test_recipient_list_context_ohne_request(tmp_path):
    sync = _sync(tmp_path, FakePaperless())

    class _Seite:
        page, total_pages, count = 2, 3, 41

    async def fake(*, page, search, only_missing):
        assert (page, search, only_missing) == (9, "x", True)
        return ["zeile"], _Seite(), None

    sync.list_recipient_documents = fake  # type: ignore[method-assign]
    ctx = await sync.recipient_list_context(9, "x", True, doc=4)
    assert ctx["rows"] == ["zeile"]
    assert ctx["page"] == 2  # tatsächlich angezeigte Seite
    assert ctx["total_pages"] == 3 and ctx["count"] == 41
    assert ctx["options"] == [] and ctx["field_present"] is False
    assert ctx["fragment_query"] == "q=x&missing=1&page=2"
    assert ctx["filters"] == {"q": "x", "missing": True}
    assert ctx["panel_enabled"] is True and ctx["current_doc"] == 4


# ---- 1.5 Ereignis pl:<id> ------------------------------------------------------------


def test_notify_paperless_sendet_pl_token(tmp_path):
    tokens: list[str] = []
    repo = Repository(tmp_path / "t.db", notifier=tokens.append)
    repo.notify_paperless(12)
    assert tokens == ["pl:12"]


@pytest.fixture
def mit_ereignissen(tmp_path):
    fake = FakePaperless()
    sync = _sync(tmp_path, fake)
    tokens: list[str] = []
    sync.repo.set_notifier(tokens.append)
    return sync, fake, tokens


async def test_save_metadata_meldet_nur_bei_aenderung(mit_ereignissen):
    sync, fake, tokens = mit_ereignissen
    await sync.save_metadata(7, _form(), ORIG, MOD, confirm_new=False, user="s")
    assert tokens == []
    await sync.save_metadata(7, _form(title="Neu"), ORIG, MOD, confirm_new=False, user="s")
    assert tokens == ["pl:7"]


async def test_save_metadata_fehler_meldet_nichts(mit_ereignissen):
    from app.paperless_sync import MetadataError

    sync, fake, tokens = mit_ereignissen
    with pytest.raises(MetadataError):
        await sync.save_metadata(
            7, _form(title="Neu"), ORIG, "2020-01-01T00:00:00Z", confirm_new=False, user="s"
        )
    assert tokens == []


async def test_notizen_melden_ereignis(mit_ereignissen):
    sync, fake, tokens = mit_ereignissen
    await sync.add_note(7, "Hallo", "s")
    await sync.delete_note(7, 3, "s")
    assert tokens == ["pl:7", "pl:7"]


async def test_leere_notiz_meldet_nichts(mit_ereignissen):
    from app.paperless_sync import MetadataError

    sync, fake, tokens = mit_ereignissen
    with pytest.raises(MetadataError):
        await sync.add_note(7, "  ", "s")
    assert tokens == []


async def test_loeschen_meldet_ereignis_nach_erfolg(mit_ereignissen):
    sync, fake, tokens = mit_ereignissen
    await sync.delete_document(7, "s")
    assert tokens[-1] == "pl:7"  # davor ggf. das bestehende rec:7 aus dem Aufräumen


async def test_loeschen_verboten_meldet_nichts(mit_ereignissen):
    from app.paperless_sync import MetadataError

    sync, fake, tokens = mit_ereignissen
    fake.fail[("DELETE", "/api/documents/7/")] = httpx.Response(403)
    with pytest.raises(MetadataError):
        await sync.delete_document(7, "s")
    assert tokens == []
