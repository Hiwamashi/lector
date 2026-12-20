"""Zugangsschicht im Modus `oidc` (Change plattform-anmeldung, Tasks 2.2 und 2.3).

Die Routen der Plattform-Anmeldung (`/login/callback`, `/api/v1/login/start`, `/exchange`)
testet `test_oidc_login.py`. Hier zählt nur, was die Zugangsprüfung mit ihnen tut: offen
(also nicht 401) im Modus `oidc`, im Modus `paperless` 404, im Modus `none` 404.
"""

from __future__ import annotations

import base64
import importlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from test_web import _setup_test_environment
from test_web_auth import _make_client as _make_paperless_client

import app.config
import app.main
from app.auth import sign_app_token
from app.db import connect, init_db
from app.oidc import OidcClient
from app.repository import Repository

GEHEIMNIS = "geheimnis-oidc"
HTML = {"Accept": "text/html"}
EIGENE_HERKUNFT = {"Origin": "http://testserver"}


def _keine_verbindung(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("Plattform nicht erreichbar")


@contextmanager
def _make_client(tmp_path, monkeypatch, *, mode="oidc"):
    """Startet die App frisch im gewünschten Modus. Liefert `(TestClient, app)`."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    _setup_test_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("AUTH_MODE", mode)
    monkeypatch.setenv("LECTOR_SECRET_KEY", GEHEIMNIS)
    monkeypatch.setenv("PAPERLESS_URL", "http://paperless.invalid")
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
                app.main.app.state.settings,
                transport=httpx.MockTransport(_keine_verbindung),
            )
        yield c, app.main.app


def _cookie(sid: str) -> dict[str, str]:
    raw = base64.b64encode(json.dumps({"sid": sid}).encode("utf-8"))
    return {"Cookie": "lector_session=" + TimestampSigner(GEHEIMNIS).sign(raw).decode("utf-8")}


@pytest.fixture
def oidc(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch) as pair:
        yield pair


@pytest.fixture
def oidc_angemeldet(oidc):
    c, application = oidc
    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    return c, application, _cookie(sid)


# --- 2.3: offene und geschützte Pfade im Modus oidc ----------------------------------------


def test_oidc_ist_ein_anmeldemodus_mit_geschuetzter_oberflaeche(oidc):
    c, _ = oidc
    resp = c.get("/", headers=HTML, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2F"
    assert c.get("/events").status_code == 401
    assert c.get("/fragment/documents").status_code == 401
    assert c.get("/api/v1/documents").status_code == 401
    assert c.get("/api/v1/documents").json()["error"]["code"] == "not_authenticated"


def test_oidc_offene_pfade_ohne_sitzung(oidc):
    c, _ = oidc
    assert c.get("/healthz").status_code == 200
    assert c.get("/static/app.css").status_code != 401
    assert c.get("/login", headers=HTML).status_code != 401
    info = c.get("/api/info")
    assert info.status_code == 200 and info.json()["auth_mode"] == "oidc"


@pytest.mark.parametrize(
    ("methode", "pfad"),
    [
        ("get", "/login/callback"),
        ("get", "/api/v1/login/start"),
        ("post", "/api/v1/login/exchange"),
    ],
)
def test_oidc_rueckkehr_und_app_anmeldung_sind_ohne_sitzung_offen(oidc, methode, pfad):
    c, _ = oidc
    # Entscheidend ist: nicht 401/403/303 (die Zugangsprüfung lässt die Anfrage durch).
    resp = getattr(c, methode)(pfad, headers=HTML, follow_redirects=False)
    assert resp.status_code not in (401, 403, 303), resp.status_code


def test_oidc_einloesung_ist_von_der_herkunftspruefung_ausgenommen(oidc):
    c, _ = oidc
    # Ohne Origin/Referer: Würde die Herkunftsprüfung greifen, wäre es 401 oder 403.
    resp = c.post("/api/v1/login/exchange", json={"code": "x", "verifier": "y"})
    # Die Route selbst antwortet (unbekannter Code), nicht die Zugangs- oder Herkunftsprüfung.
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_credentials"


def test_oidc_andere_zustandsaendernde_pfade_bleiben_geschuetzt(oidc):
    c, _ = oidc
    assert c.post("/logout", headers=EIGENE_HERKUNFT, follow_redirects=False).status_code in (
        303,
        401,
    )
    ohne_herkunft = c.post("/logout", follow_redirects=False)
    assert ohne_herkunft.status_code == 403
    # Auch die Rückkehr-Pfade sind keine Hintertür: Unterpfade und Verwandte bleiben zu.
    assert c.get("/login/callback/x", headers=HTML, follow_redirects=False).status_code == 303
    assert c.get("/api/v1/login/exchange/x").status_code == 401
    assert c.get("/api/v1/login/starten").status_code == 401


def test_oidc_sitzung_gilt_fuer_cookie_und_zugangsschluessel(oidc_angemeldet):
    c, application, cookie = oidc_angemeldet
    assert c.get("/auth/status", headers=cookie).status_code == 204
    sid = application.state.repo.create_web_session("app-nutzer", auth_source="oidc")
    token = sign_app_token(GEHEIMNIS, sid)
    resp = c.get("/api/v1/documents", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


def test_oidc_logout_mit_eigener_herkunft_beendet_die_sitzung(oidc_angemeldet):
    c, application, cookie = oidc_angemeldet

    resp = c.post("/logout", headers={**cookie, **EIGENE_HERKUNFT}, follow_redirects=False)
    assert resp.status_code == 200  # eigene Seite „Abgemeldet“ (Weiterleitung: test_oidc_login)
    assert c.get("/auth/status", headers=cookie).status_code == 401


def test_angemeldete_person_waehrend_eines_plattform_ausfalls(oidc_angemeldet):
    """Szenario „Plattform fällt aus“: Eine bestehende Sitzung (Cookie und Schlüssel) arbeitet
    weiter, ohne dass Lector die Plattform auch nur anfragt."""
    c, application, cookie = oidc_angemeldet
    aufrufe: list[httpx.Request] = []

    def ausfall(request: httpx.Request) -> httpx.Response:
        aufrufe.append(request)
        raise httpx.ConnectError("Plattform nicht erreichbar")

    application.state.oidc = OidcClient.from_settings(
        application.state.settings, transport=httpx.MockTransport(ausfall)
    )
    assert c.get("/", headers={**HTML, **cookie}, follow_redirects=False).status_code == 200
    assert c.get("/auth/status", headers=cookie).status_code == 204
    sid = application.state.repo.create_web_session("app-nutzer", auth_source="oidc")
    kopf = {"Authorization": f"Bearer {sign_app_token(GEHEIMNIS, sid)}"}
    assert c.get("/api/v1/documents", headers=kopf).status_code == 200
    assert aufrufe == []
    # Nur eine neue Anmeldung scheitert: Hinweisseite, kein Absturz.
    ohne_sitzung = c.get("/login", headers=HTML, follow_redirects=False)
    assert ohne_sitzung.status_code in (200, 303)


def test_start_ohne_erreichbare_plattform(tmp_path, monkeypatch):
    """Szenario „Start ohne Plattform“: Der Lifespan im Modus `oidc` fragt die Plattform
    nicht an; die Anwendung startet und `/healthz` antwortet."""
    aufrufe: list[httpx.Request] = []

    def ausfall(request: httpx.Request) -> httpx.Response:
        aufrufe.append(request)
        raise httpx.ConnectError("Plattform nicht erreichbar")

    echt = OidcClient.from_settings.__func__
    monkeypatch.setattr(
        OidcClient,
        "from_settings",
        classmethod(
            lambda cls, settings, transport=None: echt(
                cls, settings, transport=httpx.MockTransport(ausfall)
            )
        ),
    )
    with _make_client(tmp_path, monkeypatch) as (c, application):
        assert application.state.settings.auth_mode == "oidc"
        assert aufrufe == []  # beim Start kein Netzaufruf
        assert c.get("/healthz").status_code == 200


def test_paperless_lehnt_die_neuen_pfade_mit_404_ab(tmp_path, monkeypatch):
    with _make_paperless_client(tmp_path, monkeypatch) as (c, _app, _fake):
        # Offen, aber ohne Funktion: 404 mit Fehlercode (Spec), nicht 401.
        assert c.get("/login/callback", headers=HTML, follow_redirects=False).status_code == 404
        start = c.get("/api/v1/login/start")
        assert start.status_code == 404
        assert start.json()["error"]["code"] == "not_found"
        exchange = c.post("/api/v1/login/exchange", json={})
        assert exchange.status_code == 404
        assert exchange.json()["error"]["code"] == "not_found"


def test_modus_none_kennt_die_neuen_pfade_nicht(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, mode="none") as (c, _app):
        assert c.get("/login/callback").status_code == 404
        assert c.get("/api/v1/login/start").status_code == 404
        assert c.get("/api/info").json()["auth_mode"] == "none"


# --- 2.2: Sitzungsherkunft -----------------------------------------------------------------


def _quellen(db_path) -> dict[str, str]:
    con = sqlite3.connect(db_path)
    try:
        return dict(con.execute("SELECT username, auth_source FROM web_sessions"))
    finally:
        con.close()


def test_repository_haelt_die_herkunft_fest(tmp_path):
    repo = Repository(tmp_path / "lector.db")
    try:
        alt = repo.create_web_session("a")  # Standard
        neu = repo.create_web_session("b", auth_source="oidc")
        assert repo.get_web_session_source(alt) == "paperless"
        assert repo.get_web_session_source(neu) == "oidc"
        assert repo.get_web_session_source("unbekannt") is None
    finally:
        repo.close()


def test_delete_web_sessions_not_from(tmp_path):
    repo = Repository(tmp_path / "lector.db")
    try:
        repo.create_web_session("p1")
        repo.create_web_session("p2", auth_source="paperless")
        o1 = repo.create_web_session("o1", auth_source="oidc")
        assert repo.delete_web_sessions_not_from("oidc") == 2
        assert repo.get_web_session(o1) is not None
        assert repo.delete_web_sessions_not_from("oidc") == 0
        assert repo.delete_web_sessions_not_from(None) == 1
        assert repo.get_web_session(o1) is None
    finally:
        repo.close()


def test_migration_einer_bestehenden_datenbank_setzt_paperless(tmp_path):
    db = tmp_path / "alt.db"
    con = sqlite3.connect(db)
    con.executescript(
        """
        CREATE TABLE web_sessions (
            id TEXT PRIMARY KEY, username TEXT NOT NULL,
            created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
        );
        INSERT INTO web_sessions VALUES ('alte-sid', 'sascha',
            '2026-12-01 10:00:00', '2026-12-01 10:00:00');
        """
    )
    con.commit()
    con.close()

    conn = connect(db)
    try:
        init_db(conn)
        init_db(conn)  # idempotent
        row = conn.execute("SELECT auth_source FROM web_sessions WHERE id='alte-sid'").fetchone()
        assert row["auth_source"] == "paperless"
    finally:
        conn.close()


def test_wechsel_des_anmeldemodus_und_rueckfall(tmp_path, monkeypatch):
    db_path = tmp_path / "data" / "lector.db"

    def sitzung_anlegen(application, quelle):
        return application.state.repo.create_web_session("sascha", auth_source=quelle)

    # 1. Betrieb mit paperless: eine Sitzung dieser Herkunft.
    with _make_client(tmp_path, monkeypatch, mode="paperless") as (c, application):
        sid_paperless = sitzung_anlegen(application, "paperless")
        assert c.get("/auth/status", headers=_cookie(sid_paperless)).status_code == 204

    # 2. Wechsel auf oidc: die Paperless-Sitzung ist weg, eine oidc-Sitzung funktioniert.
    with _make_client(tmp_path, monkeypatch, mode="oidc") as (c, application):
        assert c.get("/auth/status", headers=_cookie(sid_paperless)).status_code == 401
        assert _quellen(db_path) == {}
        sid_oidc = sitzung_anlegen(application, "oidc")
        assert c.get("/auth/status", headers=_cookie(sid_oidc)).status_code == 204

    # Neustart im selben Modus: die Sitzung bleibt.
    with _make_client(tmp_path, monkeypatch, mode="oidc") as (c, _application):
        assert c.get("/auth/status", headers=_cookie(sid_oidc)).status_code == 204

    # 3. Rückfall auf paperless: die oidc-Sitzung ist ungültig.
    with _make_client(tmp_path, monkeypatch, mode="paperless") as (c, _application):
        assert c.get("/auth/status", headers=_cookie(sid_oidc)).status_code == 401
        assert _quellen(db_path) == {}


def test_modus_none_loescht_beim_start_alle_sitzungen(tmp_path, monkeypatch):
    db_path = tmp_path / "data" / "lector.db"
    with _make_client(tmp_path, monkeypatch, mode="oidc") as (_c, application):
        application.state.repo.create_web_session("a", auth_source="oidc")
        application.state.repo.create_web_session("b", auth_source="paperless")
        assert len(_quellen(db_path)) == 2
    with _make_client(tmp_path, monkeypatch, mode="none") as (_c, _application):
        assert _quellen(db_path) == {}


def test_anmeldung_ueber_paperless_schreibt_herkunft_paperless(tmp_path, monkeypatch):
    with _make_paperless_client(tmp_path, monkeypatch) as (c, application, _fake):
        resp = c.post(
            "/login",
            data={"username": "sascha", "password": "pw"},
            headers=EIGENE_HERKUNFT,
            follow_redirects=False,
        )
        assert resp.status_code == 303
        assert _quellen(application.state.settings.db_path) == {"sascha": "paperless"}


def test_zeitstempelformat_der_sitzung_unveraendert(tmp_path):
    repo = Repository(tmp_path / "lector.db")
    try:
        sid = repo.create_web_session("a", auth_source="oidc")
        _name, created, _seen = repo.get_web_session(sid)
        datetime.strptime(created, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    finally:
        repo.close()
