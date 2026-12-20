"""Web-Zugang im Anmeldemodus (`oidc`): Sitzung, Zugangsprüfung, Herkunftsprüfung,
Schutz-Header, entfernte Schnittstellenbeschreibung. Die Sitzungen legen die Tests direkt
an; den Ablauf der Plattform-Anmeldung prüft `test_oidc_login.py`."""

from __future__ import annotations

import asyncio
import base64
import importlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from test_web import _setup_test_environment

import app.config
import app.main
import app.worker
from app.auth import sign_app_token
from app.oidc import OidcClient
from app.repository import Repository

HTML = {"Accept": "text/html"}
EIGENE_HERKUNFT = {"Origin": "http://testserver"}


def _keine_verbindung(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("Plattform nicht erreichbar")


@contextmanager
def _make_client(tmp_path, monkeypatch, *, mode="oidc", secret="geheimnis-a", secure=False):
    """Startet die App frisch (Reload, wie die Fixture `client` in test_web.py) und liefert
    ``(TestClient, app)``."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    _setup_test_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("AUTH_MODE", mode)
    monkeypatch.setenv("PAPERLESS_URL", "http://paperless.invalid")
    monkeypatch.setenv("LECTOR_SECRET_KEY", secret)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true" if secure else "false")
    monkeypatch.setenv("OIDC_ISSUER", "https://login.example.test/application/o/lector/")
    monkeypatch.setenv("OIDC_CLIENT_ID", "lector-client")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "platzhalter-kein-echtes-geheimnis")
    monkeypatch.setenv("LECTOR_PUBLIC_URL", "https://lector.example.test")
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    with TestClient(app.main.app) as c:
        if mode == "oidc":
            # Nie ins Netz: Ohne nachgestellte Plattform ist sie "nicht erreichbar".
            app.main.app.state.oidc = OidcClient.from_settings(
                app.main.app.state.settings, transport=httpx.MockTransport(_keine_verbindung)
            )
        yield c, app.main.app


def _login(c, username="sascha"):
    """Legt eine Sitzung der Herkunft `oidc` an und trägt das Cookie ein. Liefert die Antwort
    auf einen ersten Abruf der Startseite (sie trägt das erneuerte Cookie)."""
    application = app.main.app
    sid = application.state.repo.create_web_session(username, auth_source="oidc")
    payload = base64.b64encode(json.dumps({"sid": sid}).encode("utf-8"))
    c.cookies.set(
        "lector_session",
        TimestampSigner(application.state.session_secret).sign(payload).decode(),
        domain="testserver.local",
        path="/",
    )
    return c.get("/", headers=HTML)


@pytest.fixture
def auth_client(tmp_path, monkeypatch):
    """AUTH_MODE=oidc, angemeldet als `sascha`."""
    with _make_client(tmp_path, monkeypatch) as (c, application):
        assert _login(c).status_code == 200
        yield c, application


@pytest.fixture
def anon_client(tmp_path, monkeypatch):
    """AUTH_MODE=oidc, nicht angemeldet."""
    with _make_client(tmp_path, monkeypatch) as pair:
        yield pair


@pytest.fixture
def plain_client(tmp_path, monkeypatch):
    """AUTH_MODE=none (Standard)."""
    with _make_client(tmp_path, monkeypatch, mode="none") as pair:
        yield pair


# --- Zugangsprüfung ----------------------------------------------------------------------


def _schreibe(repo, sql, params):
    """Schreibt direkt in die Test-Datenbank, aber hinter der Sperre des Repositorys.

    Die App teilt eine SQLite-Verbindung über Threads. Ein Commit an `repo._lock` vorbei
    kollidiert mit gleichzeitigen Zugriffen der Hintergrundaufgaben („cannot commit - no
    transaction is active“, auf CI-Runnern beobachtet).
    """
    with repo._lock:
        repo._conn.execute(sql, params)
        repo._conn.commit()


def test_offene_pfade_ohne_sitzung(anon_client):
    c, _ = anon_client
    assert c.get("/healthz").status_code == 200
    assert c.get("/static/app.css").status_code == 200
    assert c.get("/login", headers=HTML, follow_redirects=False).status_code != 401


def test_seite_ohne_sitzung_leitet_mit_next_zur_anmeldung(anon_client):
    c, _ = anon_client
    resp = c.get("/invoices?status=done", headers=HTML, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2Finvoices%3Fstatus%3Ddone"


def test_fragment_und_events_ohne_sitzung_401(anon_client):
    c, _ = anon_client
    for path in ("/fragment/history", "/events", "/auth/status"):
        # Auch mit Browser-Accept: diese Pfade antworten immer 401 ohne Inhalt.
        resp = c.get(path, headers=HTML, follow_redirects=False)
        assert resp.status_code == 401, path
        assert resp.content == b""


def test_nicht_html_anfrage_ohne_sitzung_401(anon_client):
    c, _ = anon_client
    resp = c.get("/", headers={"Accept": "application/json"}, follow_redirects=False)
    assert resp.status_code == 401


def test_post_aktion_ohne_sitzung_wird_nicht_ausgefuehrt(anon_client, tmp_path):
    c, _ = anon_client
    resp = c.post(
        "/upload",
        files=[("files", ("scan.pdf", b"%PDF-1.4 x", "application/pdf"))],
        headers={**HTML, **EIGENE_HERKUNFT},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"
    assert list((tmp_path / "scan-in").iterdir()) == []


def test_auth_status_angemeldet_204(auth_client):
    c, _ = auth_client
    assert c.get("/auth/status").status_code == 204


def test_seite_mit_sitzung_erreichbar(auth_client):
    c, _ = auth_client
    assert c.get("/", headers=HTML).status_code == 200
    assert c.get("/fragment/history").status_code == 200


# --- Herkunftsprüfung --------------------------------------------------------------------


def test_post_mit_fremder_herkunft_403(auth_client):
    c, _ = auth_client
    resp = c.post(
        "/logout",
        headers={"Origin": "https://paperless.nerd-wg.eu"},
        follow_redirects=False,
    )
    assert resp.status_code == 403
    # Die Sitzung besteht weiter.
    assert c.get("/auth/status").status_code == 204


def test_post_ohne_origin_und_referer_403(auth_client):
    c, _ = auth_client
    assert c.post("/logout", follow_redirects=False).status_code == 403


def test_post_mit_eigener_herkunft_funktioniert(auth_client, tmp_path):
    c, _ = auth_client
    resp = c.post(
        "/upload",
        files=[("files", ("scan.pdf", b"%PDF-1.4 x", "application/pdf"))],
        headers=EIGENE_HERKUNFT,
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert [p.name for p in (tmp_path / "scan-in").iterdir()] == ["scan.pdf"]


def test_post_mit_eigenem_referer_funktioniert(auth_client):
    c, _ = auth_client
    resp = c.post(
        "/logout", headers={"Referer": "http://testserver/invoices"}, follow_redirects=False
    )
    assert resp.status_code == 200


# --- Anmeldeseite ------------------------------------------------------------------------


def test_login_seite_mit_sitzung_leitet_zur_startseite(auth_client):
    c, _ = auth_client
    resp = c.get("/login", headers=HTML, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/"


def _anmeldeseite(c):
    """Die Seite mit Hinweis und Link zur Plattform (Rückkehr ohne begonnene Anmeldung)."""
    resp = c.get("/login/callback", headers=HTML)
    assert resp.status_code == 400
    return resp.text


def test_anmeldeseite_ohne_formular_navigation_und_inline_code(anon_client):
    c, _ = anon_client
    html = _anmeldeseite(c)
    assert "topnav" not in html
    assert "<script>" not in html and ' style="' not in html
    assert "<form" not in html and 'type="password"' not in html
    assert "Mit KIT-Plattform anmelden" in html
    assert "Abmelden" not in html


def test_anmeldeseite_laedt_kein_app_js(anon_client):
    """app.js öffnet /events; ohne Sitzung führte dessen 401 auf der Anmeldeseite zu einer
    Umleitungsschleife mit endlos verschachteltem next (431 Request Header Fields Too Large)."""
    c, _ = anon_client
    assert "app.js" not in _anmeldeseite(c)
    _login(c)
    assert "app.js" in c.get("/").text


def test_post_login_nimmt_keine_anmeldung_an(anon_client):
    c, _ = anon_client
    resp = c.post(
        "/login",
        data={"username": "sascha", "password": "egal"},
        headers=EIGENE_HERKUNFT,
        follow_redirects=False,
    )
    assert resp.status_code in (404, 405)
    assert "set-cookie" not in resp.headers
    assert c.get("/auth/status").status_code == 401


def test_abmelden(auth_client):
    c, _ = auth_client
    resp = c.post("/logout", headers=EIGENE_HERKUNFT, follow_redirects=False)
    # Im Modus `oidc` führt das Abmelden zur Seite der Plattform bzw. zu "Abgemeldet" (200).
    assert resp.status_code == 200
    cookie = resp.headers["set-cookie"].lower()
    assert "max-age=0" in cookie
    assert c.get("/auth/status").status_code == 401
    assert c.get("/", headers=HTML, follow_redirects=False).status_code == 303


# --- Sitzung -----------------------------------------------------------------------------


def _session_cookies(resp):
    return [h for h in resp.headers.get_list("set-cookie") if h.startswith("lector_session=")]


def test_angemeldete_antwort_erneuert_cookie_und_hat_attribute(auth_client):
    c, _ = auth_client
    resp = c.get("/", headers=HTML)
    (cookie,) = _session_cookies(resp)
    lowered = cookie.lower()
    assert "max-age=2592000" in lowered  # 30 Tage
    assert "httponly" in lowered
    assert "samesite=strict" in lowered
    assert "path=/" in lowered
    assert "secure" not in lowered  # SESSION_COOKIE_SECURE aus


def test_ohne_sitzung_kein_cookie(anon_client):
    c, _ = anon_client
    assert _session_cookies(c.get("/login")) == []
    assert _session_cookies(c.get("/", headers=HTML, follow_redirects=False)) == []


def test_manipuliertes_cookie_ist_keine_sitzung(auth_client):
    c, _ = auth_client
    gueltig = c.cookies.get("lector_session")
    assert gueltig
    for kaputt in (gueltig[:-3] + "xyz", "selbstgebaut", gueltig + "x"):
        c.cookies.clear()
        c.cookies.set("lector_session", kaputt)
        assert c.get("/auth/status").status_code == 401


def test_anderes_geheimnis_macht_cookie_ungueltig(tmp_path, monkeypatch):
    with _make_client(tmp_path / "a", monkeypatch, secret="geheimnis-a") as (c, _):
        _login(c)
        cookie = c.cookies.get("lector_session")
        assert c.get("/auth/status").status_code == 204
    # Die Sitzungsliste liegt in der DB: gleiche Daten, nur das Geheimnis unterscheidet sich.
    with _make_client(tmp_path / "a", monkeypatch, secret="geheimnis-a") as (c, _):
        c.cookies.set("lector_session", cookie)
        assert c.get("/auth/status").status_code == 204  # gleiches Geheimnis = gültig
    with _make_client(tmp_path / "a", monkeypatch, secret="geheimnis-b") as (c, _):
        c.cookies.set("lector_session", cookie)
        assert c.get("/auth/status").status_code == 401


def test_secure_cookie_nur_mit_schalter(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, secure=True) as (c, _):
        resp = _login(c)
        (cookie,) = _session_cookies(resp)
        assert "secure" in cookie.lower()
        assert "httponly" in cookie.lower() and "samesite=strict" in cookie.lower()


def test_hinweis_bei_secure_cookie_ueber_http(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, secure=True) as (c, _):
        assert "http</code> geöffnet" in _anmeldeseite(c)
    with _make_client(tmp_path / "x", monkeypatch, secure=False) as (c, _):
        assert "http</code> geöffnet" not in _anmeldeseite(c)


# --- Topbar ------------------------------------------------------------------------------


def test_topbar_zeigt_nutzer_und_abmelden_im_modus_oidc(auth_client):
    c, _ = auth_client
    html = c.get("/", headers=HTML).text
    assert "sascha" in html
    assert 'action="/logout"' in html and "Abmelden" in html


def test_topbar_ohne_abmelden_im_modus_none(plain_client):
    c, _ = plain_client
    html = c.get("/").text
    assert "Abmelden" not in html and "/logout" not in html


# --- Modus none bleibt unverändert -------------------------------------------------------


def test_modus_none_ohne_sitzung_cookie_oder_schluesseldatei(plain_client, tmp_path):
    c, _ = plain_client
    resp = c.get("/")
    assert resp.status_code == 200
    assert "set-cookie" not in resp.headers
    assert not (tmp_path / "data" / "session.key").exists()


def test_modus_none_keine_herkunftspruefung(plain_client):
    c, _ = plain_client
    resp = c.post("/upload", files=[], follow_redirects=False)
    assert resp.status_code != 403
    assert c.get("/fragment/history").status_code == 200


@pytest.mark.parametrize("path", ["/login", "/auth/status"])
def test_modus_none_auth_pfade_nicht_vorhanden(plain_client, path):
    c, _ = plain_client
    assert c.get(path).status_code == 404


def test_modus_none_logout_nicht_vorhanden(plain_client):
    c, _ = plain_client
    assert c.post("/logout", follow_redirects=False).status_code == 404


# --- Schnittstellenbeschreibung ----------------------------------------------------------


@pytest.mark.parametrize("mode", ["none", "oidc"])
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_keine_schnittstellenbeschreibung(tmp_path, monkeypatch, mode, path):
    with _make_client(tmp_path, monkeypatch, mode=mode) as (c, _):
        if mode == "oidc":
            _login(c)
        assert c.get(path, headers=HTML, follow_redirects=False).status_code == 404


# --- Schutz-Header -----------------------------------------------------------------------


def _assert_standard_header(resp):
    csp = resp.headers["content-security-policy"]
    assert csp.startswith("default-src 'self'")
    assert "frame-ancestors 'none'" in csp and "style-src-attr 'unsafe-inline'" in csp
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "same-origin"
    assert resp.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/", "/fragment/history", "/healthz", "/static/app.css"])
def test_schutz_header_modus_none(plain_client, path):
    c, _ = plain_client
    _assert_standard_header(c.get(path))


def test_schutz_header_auch_auf_zugangsantworten(anon_client):
    c, _ = anon_client
    _assert_standard_header(c.get("/", headers=HTML, follow_redirects=False))  # 303
    _assert_standard_header(c.get("/events"))  # 401
    _assert_standard_header(c.post("/logout", follow_redirects=False))  # 403


def test_schutz_header_auf_events_ohne_puffern(plain_client):
    """/events streamt endlos; ein TestClient-Aufruf würde hängen. Deshalb die App direkt
    per ASGI ansprechen und nach dem Antwortkopf abbrechen."""
    _, application = plain_client

    class Fertig(Exception):
        pass

    gesehen: dict = {}

    async def run():
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/events",
            "raw_path": b"/events",
            "root_path": "",
            "query_string": b"",
            "headers": [(b"host", b"testserver")],
            "client": ("testclient", 1),
            "server": ("testserver", 80),
        }

        async def receive():
            await asyncio.sleep(3600)

        async def send(message):
            if message["type"] == "http.response.start":
                gesehen.update({k.decode(): v.decode() for k, v in message["headers"]})
                raise Fertig

        with pytest.raises(Fertig):
            await application(scope, receive, send)

    asyncio.run(run())
    assert gesehen["content-type"].startswith("text/event-stream")
    assert gesehen["content-security-policy"].startswith("default-src 'self'")
    assert gesehen["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("mode", ["none", "oidc"])
def test_vorschau_behaelt_eigene_frame_header(tmp_path, monkeypatch, mode):
    with _make_client(tmp_path, monkeypatch, mode=mode) as (c, application):
        if mode == "oidc":
            _login(c)

        async def fake_preview(invoice_id):
            return b"%PDF-1.4 x", "application/pdf"

        monkeypatch.setattr(application.state.sync, "fetch_preview", fake_preview)
        resp = c.get("/invoices/1/preview")
        assert resp.status_code == 200
        csp = resp.headers["content-security-policy"]
        assert "frame-ancestors 'self'" in csp
        assert "script-src 'none'" in csp
        assert resp.headers["x-frame-options"] == "SAMEORIGIN"
        assert resp.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("mode", ["none", "oidc"])
def test_paperless_vorschau_behaelt_frame_header_und_weist_aktive_inhalte_ab(
    tmp_path, monkeypatch, mode
):
    with _make_client(tmp_path, monkeypatch, mode=mode) as (c, application):
        if mode == "oidc":
            anonym = c.get("/paperless/9/preview", headers=HTML, follow_redirects=False)
            assert anonym.status_code == 303  # ohne Anmeldung nicht erreichbar
            _login(c)

        inhalt = {"typ": "application/pdf"}

        async def fake_preview(paperless_id):
            return b"%PDF-1.4 x", inhalt["typ"]

        monkeypatch.setattr(application.state.sync, "fetch_document_preview", fake_preview)
        resp = c.get("/paperless/9/preview")
        assert resp.status_code == 200
        assert "frame-ancestors 'self'" in resp.headers["content-security-policy"]
        assert "script-src 'none'" in resp.headers["content-security-policy"]
        assert resp.headers["x-frame-options"] == "SAMEORIGIN"
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["cache-control"] == "private, max-age=300"

        inhalt["typ"] = "text/html"
        assert c.get("/paperless/9/preview").status_code == 415


@pytest.mark.parametrize(
    "content_type", ["application/pdf", "image/png", "image/jpeg", "image/tiff; x=1"]
)
def test_vorschau_laesst_dokumenttypen_durch(tmp_path, monkeypatch, content_type):
    with _make_client(tmp_path, monkeypatch, mode="none") as (c, application):

        async def fake_preview(invoice_id):
            return b"daten", content_type

        monkeypatch.setattr(application.state.sync, "fetch_preview", fake_preview)
        assert c.get("/invoices/1/preview").status_code == 200


@pytest.mark.parametrize(
    "content_type",
    ["text/html", "text/html; charset=utf-8", "image/svg+xml", "application/xhtml+xml"],
)
def test_vorschau_weist_aktive_inhalte_ab(tmp_path, monkeypatch, content_type):
    with _make_client(tmp_path, monkeypatch, mode="none") as (c, application):

        async def fake_preview(invoice_id):
            return b"<script>alert(1)</script>", content_type

        monkeypatch.setattr(application.state.sync, "fetch_preview", fake_preview)
        resp = c.get("/invoices/1/preview")
        assert resp.status_code == 415
        assert resp.text == "Vorschau nicht verfügbar"
        assert "<script>" not in resp.text


# --- Serverseitige Sitzungsliste (design.md D10) -----------------------------------------


def _signiert(secret, payload):
    raw = base64.b64encode(json.dumps(payload).encode("utf-8"))
    return TimestampSigner(secret).sign(raw).decode("utf-8")


def _ts(delta):
    return (datetime.now(UTC) - delta).strftime("%Y-%m-%d %H:%M:%S")


def _sid(c):
    # Mehrere gleichnamige Cookies (selbst gesetzt ohne Domain, vom Server mit Domain) möglich:
    # maßgeblich ist das zuletzt vom Server gesetzte.
    werte = [ck.value for ck in c.cookies.jar if ck.name == "lector_session" and ck.domain]
    data = TimestampSigner("geheimnis-a").unsign(werte[-1].encode())
    return json.loads(base64.b64decode(data))["sid"]


def test_cookie_traegt_nur_die_sid(auth_client):
    c, application = auth_client
    data = TimestampSigner("geheimnis-a").unsign(c.cookies.get("lector_session").encode())
    cookie = json.loads(base64.b64decode(data))
    assert list(cookie) == ["sid"]
    assert application.state.repo.get_web_session(cookie["sid"])[0] == "sascha"


def test_kopiertes_cookie_nach_abmelden_ist_ungueltig(auth_client):
    c, _ = auth_client
    kopie = c.cookies.get("lector_session")
    assert c.post("/logout", headers=EIGENE_HERKUNFT, follow_redirects=False).status_code == 200
    c.cookies.clear()
    c.cookies.set("lector_session", kopie)
    assert c.get("/auth/status").status_code == 401
    assert c.get("/", headers=HTML, follow_redirects=False).status_code == 303


def test_zweites_geraet_bleibt_nach_abmelden_angemeldet(auth_client):
    c, application = auth_client
    erstes = c.cookies.get("lector_session")
    c.cookies.clear()
    assert _login(c).status_code == 200
    zweites = c.cookies.get("lector_session")
    assert zweites != erstes
    c.cookies.clear()
    c.cookies.set("lector_session", erstes)
    assert c.post("/logout", headers=EIGENE_HERKUNFT, follow_redirects=False).status_code == 200
    c.cookies.clear()
    c.cookies.set("lector_session", zweites)
    assert c.get("/auth/status").status_code == 204
    assert c.post("/logout", headers=EIGENE_HERKUNFT, follow_redirects=False).status_code == 200


def test_absolute_grenze_90_tage_trotz_frischer_nutzung(auth_client, monkeypatch):
    c, application = auth_client
    # Der Retention-Loop des Workers räumt beim Start im Hintergrund abgelaufene Sitzungen
    # ab. Träfe er die hier auf 91 Tage gesetzte Zeile, liefe das spätere UPDATE auf 89 Tage
    # ins Leere (auf langsamen CI-Runnern beobachtet). Geprüft wird hier die Leseprüfung,
    # nicht das Aufräumen.
    monkeypatch.setattr(app.worker, "purge_web_sessions", lambda repo: 0)
    sid = _sid(c)
    repo = application.state.repo
    assert c.get("/auth/status").status_code == 204
    _schreibe(
        repo,
        "UPDATE web_sessions SET created_at = ?, last_seen_at = ? WHERE id = ?",
        (_ts(timedelta(days=91)), _ts(timedelta(seconds=5)), sid),
    )
    assert c.get("/auth/status").status_code == 401
    # Knapp darunter gilt sie noch.
    _schreibe(
        repo, "UPDATE web_sessions SET created_at = ? WHERE id = ?", (_ts(timedelta(days=89)), sid)
    )
    c.cookies.set("lector_session", _signiert("geheimnis-a", {"sid": sid}))
    assert c.get("/auth/status").status_code == 204


def test_leerlauf_30_tage_beendet_sitzung(auth_client):
    c, application = auth_client
    sid = _sid(c)
    repo = application.state.repo
    _schreibe(
        repo,
        "UPDATE web_sessions SET last_seen_at = ? WHERE id = ?",
        (_ts(timedelta(days=31)), sid),
    )
    resp = c.get("/", headers=HTML, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"].startswith("/login")
    # Das ungültige Cookie wird gelöscht, nicht erneuert.
    (cookie,) = _session_cookies(resp)
    assert "max-age=0" in cookie.lower()


def test_erfundene_sid_mit_gueltiger_signatur_ist_keine_sitzung(auth_client):
    c, _ = auth_client
    c.cookies.clear()
    c.cookies.set("lector_session", _signiert("geheimnis-a", {"sid": "erfunden"}))
    assert c.get("/auth/status").status_code == 401
    # Altes Format (Nutzer im Cookie) zählt ebenfalls nicht.
    c.cookies.set("lector_session", _signiert("geheimnis-a", {"user": "sascha"}))
    assert c.get("/auth/status").status_code == 401


def test_neustart_erhaelt_sitzung(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch) as (c, _):
        _login(c)
        cookie = c.cookies.get("lector_session")
    with _make_client(tmp_path, monkeypatch) as (c, _):
        c.cookies.set("lector_session", cookie)
        assert c.get("/auth/status").status_code == 204


def test_last_seen_wird_gedrosselt_geschrieben(auth_client):
    c, application = auth_client
    repo = application.state.repo
    sid = _sid(c)
    frisch = _ts(timedelta(seconds=10))
    _schreibe(repo, "UPDATE web_sessions SET last_seen_at = ? WHERE id = ?", (frisch, sid))
    for _ in range(3):
        assert c.get("/auth/status").status_code == 204
    assert repo.get_web_session(sid)[2] == frisch  # unter 60 s: nicht neu geschrieben
    alt = _ts(timedelta(minutes=5))
    _schreibe(repo, "UPDATE web_sessions SET last_seen_at = ? WHERE id = ?", (alt, sid))
    assert c.get("/auth/status").status_code == 204
    assert repo.get_web_session(sid)[2] > alt


def test_sitzungen_loesen_keinen_sse_token_aus(tmp_path):
    tokens = []
    repo = Repository(tmp_path / "t.db", notifier=tokens.append)
    sid = repo.create_web_session("sascha")
    repo.touch_web_session(sid)
    repo.delete_web_session(sid)
    repo.purge_web_sessions()
    assert tokens == []


def test_purge_entfernt_nur_abgelaufene_sitzungen(tmp_path):
    repo = Repository(tmp_path / "t.db")
    jetzt = datetime.now(UTC)
    frisch = repo.create_web_session("a", jetzt)
    leerlauf = repo.create_web_session("b", jetzt - timedelta(days=60))
    repo.touch_web_session(leerlauf, jetzt - timedelta(days=31))
    zu_alt = repo.create_web_session("c", jetzt - timedelta(days=91))
    repo.touch_web_session(zu_alt, jetzt)
    grenze = repo.create_web_session("d", jetzt - timedelta(days=89))
    repo.touch_web_session(grenze, jetzt)
    assert repo.purge_web_sessions(jetzt) == 2
    assert repo.get_web_session(frisch) and repo.get_web_session(grenze)
    assert repo.get_web_session(leerlauf) is None and repo.get_web_session(zu_alt) is None


def test_modus_none_legt_keine_sitzungen_an(plain_client):
    c, application = plain_client
    c.get("/", headers=HTML)
    c.post("/login", data={"username": "x", "password": "y"}, headers=EIGENE_HERKUNFT)
    n = application.state.repo._conn.execute("SELECT COUNT(*) FROM web_sessions").fetchone()[0]
    assert n == 0


# --- Zugangsschlüssel der App (Change ios-app, design.md D3) -----------------------------


def _api_login(c, username="sascha"):
    """Legt eine Sitzung an und liefert den Zugangsschlüssel dazu (ohne Cookie)."""
    application = app.main.app
    sid = application.state.repo.create_web_session(username, auth_source="oidc")
    c.cookies.clear()
    return sign_app_token(application.state.session_secret, sid)


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_post_mit_schluessel_ohne_origin_wird_ausgefuehrt(anon_client, tmp_path):
    c, _ = anon_client
    token = _api_login(c)
    resp = c.post(
        "/upload",
        files=[("files", ("scan.pdf", b"%PDF-1.4 x", "application/pdf"))],
        headers=_bearer(token),
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert [p.name for p in (tmp_path / "scan-in").iterdir()] == ["scan.pdf"]


def test_post_mit_cookie_ohne_origin_bleibt_403(auth_client, tmp_path):
    c, _ = auth_client
    resp = c.post(
        "/upload",
        files=[("files", ("scan.pdf", b"%PDF-1.4 x", "application/pdf"))],
        follow_redirects=False,
    )
    assert resp.status_code == 403
    assert list((tmp_path / "scan-in").iterdir()) == []


def test_schluessel_sitzung_kommt_ohne_cookie_aus_und_setzt_keins(anon_client):
    c, _ = anon_client
    token = _api_login(c)
    resp = c.get("/auth/status", headers=_bearer(token))
    assert resp.status_code == 204
    assert "set-cookie" not in resp.headers


def test_ungueltiger_schluessel_neben_gueltigem_cookie_401(auth_client):
    """Schickt die Anfrage einen Schlüssel mit, entscheidet allein er: kein Rückfall auf das
    (gültige) Cookie."""
    c, _ = auth_client
    assert c.get("/auth/status").status_code == 204
    resp = c.get("/auth/status", headers=_bearer("kein-gueltiger-schluessel"))
    assert resp.status_code == 401
    assert "set-cookie" not in resp.headers
    resp = c.get("/api/v1/documents", headers=_bearer("kein-gueltiger-schluessel"))
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "not_authenticated"


def test_cookie_wert_als_schluessel_wird_abgelehnt(auth_client):
    c, _ = auth_client
    cookie = c.cookies.get("lector_session")
    assert c.get("/auth/status", headers=_bearer(cookie)).status_code == 401


def test_api_ohne_sitzung_401_json_ohne_umleitung(anon_client):
    c, _ = anon_client
    for headers in ({}, HTML):  # auch mit Browser-Accept keine Umleitung
        resp = c.get("/api/v1/documents", headers=headers, follow_redirects=False)
        assert resp.status_code == 401
        assert "location" not in resp.headers
        assert resp.headers["content-type"].startswith("application/json")
        assert resp.json()["error"]["code"] == "not_authenticated"
        assert resp.json()["error"]["message"]
    resp = c.post("/api/v1/upload", follow_redirects=False)
    assert resp.status_code == 401


def test_options_ohne_cors_freigabe(anon_client):
    c, _ = anon_client
    token = _api_login(c)
    for headers in (
        {},
        _bearer(token),
        {"Origin": "https://fremd.example", "Access-Control-Request-Method": "GET"},
    ):
        resp = c.options("/api/v1/documents", headers=headers)
        assert not [h for h in resp.headers if h.lower().startswith("access-control-allow")]
    resp = c.get("/api/info", headers={"Origin": "https://fremd.example"})
    assert not [h for h in resp.headers if h.lower().startswith("access-control-allow")]


async def _asgi_get(application, path, headers):
    """Ruft die App direkt per ASGI auf und bricht nach dem ersten Körperblock ab (ein
    TestClient-Aufruf von /events würde hängen). Liefert Status, Header und den Block."""
    gesehen: dict = {}

    class Fertig(Exception):
        pass

    async def receive():
        await asyncio.sleep(3600)

    async def send(message):
        if message["type"] == "http.response.start":
            gesehen["status"] = message["status"]
            gesehen["headers"] = {k.decode(): v.decode() for k, v in message["headers"]}
        elif message["type"] == "http.response.body":
            gesehen["body"] = message["body"]
            raise Fertig

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver"), *headers],
        "client": ("testclient", 1),
        "server": ("testserver", 80),
    }
    with pytest.raises(Fertig):
        await application(scope, receive, send)
    return gesehen


def test_events_mit_schluessel_oeffnet_den_strom(anon_client):
    """200 und Ereignisstrom mit Zugangsschlüssel, ohne Cookie; ohne Schlüssel 401."""
    c, application = anon_client
    token = _api_login(c)

    mit = asyncio.run(
        _asgi_get(application, "/events", [(b"authorization", f"Bearer {token}".encode())])
    )
    assert mit["status"] == 200
    assert mit["headers"]["content-type"].startswith("text/event-stream")
    assert "set-cookie" not in mit["headers"]
    assert mit["body"] == b": connected\n\n"

    ohne = asyncio.run(_asgi_get(application, "/events", []))
    assert ohne["status"] == 401
