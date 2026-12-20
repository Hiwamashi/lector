"""Plattform-Anmeldung im Browser und über die App (Change plattform-anmeldung, Tasks 3.2 bis
3.5 und 4.1 bis 4.3).

Die Plattform wird mit `httpx.MockTransport` nachgestellt (`test_oidc.Plattform`); der
OidcClient der App wird nach dem Start durch einen mit diesem Transport ersetzt.
"""

from __future__ import annotations

import importlib
import logging
import sqlite3
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from fastapi.testclient import TestClient
from test_oidc import ISSUER, Plattform, _token
from test_oidc_zugang import GEHEIMNIS, _cookie
from test_oidc_zugang import _make_client as _make_mode_client
from test_web import _setup_test_environment

import app.config
import app.main
from app.oidc import OidcClient
from app.oidc_flow import (
    CODE_TTL,
    PENDING_TTL,
    LoginCodes,
    PendingLogin,
    PendingLogins,
    TtlStore,
)

OEFFENTLICH = "https://lector.example.test"
HTML = {"Accept": "text/html"}
EIGENE_HERKUNFT = {"Origin": OEFFENTLICH}
LAN = {"Host": "10.51.25.51:8001"}
APP_ZIEL = "me.krinke.lector://anmeldung"
CLIENT_SECRET = "platzhalter-kein-echtes-geheimnis"
CODE = "plattform-code-geheim"
VERIFIER = "v" * 64
CHALLENGE = create_s256_code_challenge(VERIFIER)


@contextmanager
def _make_client(tmp_path, monkeypatch, platform, *, mode="oidc"):
    """Startet die App frisch unter der öffentlichen Adresse, mit nachgestellter Plattform.
    Liefert `(TestClient, app)`."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    _setup_test_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("AUTH_MODE", mode)
    monkeypatch.setenv("LECTOR_SECRET_KEY", GEHEIMNIS)
    monkeypatch.setenv("PAPERLESS_URL", "http://paperless.invalid")
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_CLIENT_ID", "lector-client")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("LECTOR_PUBLIC_URL", OEFFENTLICH)
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    with TestClient(app.main.app, base_url=OEFFENTLICH) as c:
        application = app.main.app
        application.state.oidc = OidcClient.from_settings(
            application.state.settings, transport=httpx.MockTransport(platform.handler)
        )
        yield c, application


@pytest.fixture
def platform():
    return Plattform()


@pytest.fixture
def oidc(tmp_path, monkeypatch, platform):
    with _make_client(tmp_path, monkeypatch, platform) as pair:
        yield pair


def _beginnen(c, next_url=None):
    """`GET /login`: liefert `(Antwort, state, nonce)` der Weiterleitung zur Plattform."""
    url = "/login" + (f"?next={next_url}" if next_url else "")
    resp = c.get(url, headers=HTML, follow_redirects=False)
    assert resp.status_code == 302, resp.text
    query = parse_qs(urlsplit(resp.headers["location"]).query)
    return resp, query["state"][0], query["nonce"][0]


def _anmelden(c, platform, *, next_url=None, username="sascha"):
    """Ganze Browser-Anmeldung bis zur Rückkehr. Liefert die Antwort des Callbacks."""
    _resp, state, nonce = _beginnen(c, next_url)
    platform.id_token = _token(nonce=nonce, preferred_username=username)
    return c.get(f"/login/callback?code={CODE}&state={state}", headers=HTML, follow_redirects=False)


def _quellen(db_path) -> dict[str, str]:
    con = sqlite3.connect(db_path)
    try:
        return dict(con.execute("SELECT username, auth_source FROM web_sessions"))
    finally:
        con.close()


# --- 3.2: GET /login -----------------------------------------------------------------------


def test_login_leitet_mit_state_cookie_zur_plattform(oidc, platform):
    c, _ = oidc
    resp, state, nonce = _beginnen(c, "/documents/5")
    ziel = urlsplit(resp.headers["location"])
    assert f"{ziel.scheme}://{ziel.netloc}{ziel.path}" == (
        "https://login.example.test/application/o/authorize/"
    )
    query = parse_qs(ziel.query)
    assert query["client_id"] == ["lector-client"]
    assert query["redirect_uri"] == [OEFFENTLICH + "/login/callback"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["openid profile email"]
    cookie = resp.headers["set-cookie"]
    assert cookie.startswith("lector_oidc=")
    attribute = cookie.lower()
    assert "samesite=lax" in attribute and "httponly" in attribute
    assert "path=/login" in attribute and "max-age=600" in attribute
    assert state and nonce


def test_login_mit_sitzung_leitet_auf_die_startseite_ohne_plattform(oidc, platform):
    c, application = oidc
    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    resp = c.get("/login", headers={**HTML, **_cookie(sid)}, follow_redirects=False)
    assert resp.status_code == 303 and resp.headers["location"] == "/"
    assert platform.calls == []


def test_login_ueber_die_lan_adresse_leitet_zur_oeffentlichen_adresse(oidc, platform):
    c, _ = oidc
    resp = c.get("/login?next=/documents/5", headers={**HTML, **LAN}, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == OEFFENTLICH + "/login?next=%2Fdocuments%2F5"
    assert "set-cookie" not in resp.headers
    assert platform.calls == []
    # Ohne Rücksprungziel bleibt die Adresse schlicht.
    resp = c.get("/login", headers={**HTML, **LAN}, follow_redirects=False)
    assert resp.headers["location"] == OEFFENTLICH + "/login"


def test_login_ohne_plattform_zeigt_eigenen_grund_und_neuversuch(oidc, platform, caplog):
    c, _ = oidc
    platform.discovery_error = httpx.ConnectError("keine Verbindung")
    resp = c.get("/login", headers=HTML, follow_redirects=False)
    assert resp.status_code == 503
    assert "nicht erreichbar" in resp.text
    assert 'href="/login"' in resp.text
    assert "<form" not in resp.text.split("<main")[1]
    assert "set-cookie" not in resp.headers


def test_post_login_gibt_es_im_modus_oidc_nicht(oidc):
    c, _ = oidc
    resp = c.post(
        "/login",
        data={"username": "sascha", "password": "pw"},
        headers=EIGENE_HERKUNFT,
        follow_redirects=False,
    )
    # Keine Route für POST /login mehr: 405 (der Pfad gilt nur für GET), nie eine Anmeldung.
    assert resp.status_code in (404, 405)
    assert "set-cookie" not in resp.headers


def test_issuer_abweichung_steht_im_protokoll(oidc, platform, caplog):
    c, _ = oidc
    caplog.set_level(logging.INFO)
    gut = platform.handler

    def abweichend(request: httpx.Request) -> httpx.Response:
        antwort = gut(request)
        if request.url.path.endswith("/.well-known/openid-configuration"):
            daten = antwort.json()
            daten["issuer"] = "https://fremd.example.test/"
            return httpx.Response(200, json=daten)
        return antwort

    c.app.state.oidc = OidcClient.from_settings(
        c.app.state.settings, transport=httpx.MockTransport(abweichend)
    )
    resp = c.get("/login", headers=HTML, follow_redirects=False)
    assert resp.status_code == 503
    assert "issuer passt nicht zur Konfiguration" in _eigenes_protokoll(caplog)


# --- 3.3: GET /login/callback --------------------------------------------------------------


def test_erfolgreiche_anmeldung_antwortet_200_mit_meta_refresh(oidc, platform):
    c, application = oidc
    resp = _anmelden(c, platform, next_url="/documents/5")
    assert resp.status_code == 200
    assert 'http-equiv="refresh"' in resp.text
    assert 'content="0;url=/documents/5"' in resp.text
    assert 'href="/documents/5"' in resp.text  # sichtbarer Link
    gesetzt = " ".join(resp.headers.get_list("set-cookie")).lower()
    assert "lector_session=" in gesetzt and "samesite=strict" in gesetzt
    assert "lector_oidc=" in gesetzt and "max-age=0" in gesetzt  # State-Cookie gelöscht
    assert _quellen(application.state.settings.db_path) == {"sascha": "oidc"}
    # Die Sitzung trägt: Die Oberfläche zeigt den Namen aus der Plattform und Abmelden.
    seite = c.get("/", headers=HTML, follow_redirects=False)
    assert seite.status_code == 200
    assert "sascha" in seite.text and 'action="/logout"' in seite.text


def test_token_tausch_bindet_pkce_und_redirect(oidc, platform):
    c, _ = oidc
    resp, _state, nonce = _beginnen(c)
    challenge = parse_qs(urlsplit(resp.headers["location"]).query)["code_challenge"][0]
    platform.id_token = _token(nonce=nonce)
    state = parse_qs(urlsplit(resp.headers["location"]).query)["state"][0]
    assert (
        c.get(f"/login/callback?code={CODE}&state={state}", follow_redirects=False).status_code
        == 200
    )
    token_call = next(r for r in platform.calls if r.url.path.endswith("/token/"))
    form = parse_qs(token_call.content.decode())
    assert form["code"] == [CODE]
    assert form["redirect_uri"] == [OEFFENTLICH + "/login/callback"]
    assert create_s256_code_challenge(form["code_verifier"][0]) == challenge


def test_rueckkehr_ohne_begonnene_anmeldung(oidc, platform):
    c, application = oidc
    resp = c.get(f"/login/callback?code={CODE}&state=erfunden", headers=HTML)
    assert resp.status_code == 400
    assert "abgelaufen" in resp.text and 'href="/login"' in resp.text
    assert "lector_session" not in resp.headers.get("set-cookie", "")
    assert _quellen(application.state.settings.db_path) == {}
    assert not any(r.url.path.endswith("/token/") for r in platform.calls)


def test_rueckkehr_mit_fremdem_state_wird_abgewiesen(oidc, platform):
    c, application = oidc
    _resp, _state, nonce = _beginnen(c)
    platform.id_token = _token(nonce=nonce)
    resp = c.get(f"/login/callback?code={CODE}&state=anderer-state", headers=HTML)
    assert resp.status_code == 400
    assert _quellen(application.state.settings.db_path) == {}


def test_wiederholte_rueckkehr_legt_keine_zweite_sitzung_an(oidc, platform):
    c, application = oidc
    resp, state, nonce = _beginnen(c)
    cookie = resp.headers["set-cookie"].split(";")[0]
    platform.id_token = _token(nonce=nonce)
    erst = c.get(f"/login/callback?code={CODE}&state={state}", follow_redirects=False)
    assert erst.status_code == 200
    # Zweiter Aufruf mit einer Kopie des State-Cookies (der Browser hat es gelöscht).
    c.cookies.clear()
    zweit = c.get(
        f"/login/callback?code={CODE}&state={state}",
        headers={"Cookie": cookie},
        follow_redirects=False,
    )
    assert zweit.status_code == 400
    assert _quellen(application.state.settings.db_path) == {"sascha": "oidc"}


def test_plattform_verweigert_den_zugang(oidc, platform):
    c, application = oidc
    _resp, state, _nonce = _beginnen(c)
    resp = c.get(f"/login/callback?error=access_denied&state={state}", headers=HTML)
    assert resp.status_code == 200
    assert "abgelehnt oder abgebrochen" in resp.text and 'href="/login"' in resp.text
    assert "lector_session" not in resp.headers.get("set-cookie", "")
    assert _quellen(application.state.settings.db_path) == {}
    assert not any(r.url.path.endswith("/token/") for r in platform.calls)


@pytest.mark.parametrize(
    "ziel", ["https://boese.example/x", "//boese.example/x", "/\\boese.example", "javascript:1"]
)
def test_fremdes_ruecksprungziel_fuehrt_auf_die_startseite(oidc, platform, ziel):
    c, _ = oidc
    resp = _anmelden(c, platform, next_url=ziel)
    assert resp.status_code == 200
    assert 'content="0;url=/"' in resp.text and "boese" not in resp.text


def test_ungueltiges_token_ergibt_keine_sitzung(oidc, platform):
    c, application = oidc
    _resp, state, _nonce = _beginnen(c)
    platform.id_token = _token(nonce="fremde-nonce")
    resp = c.get(f"/login/callback?code={CODE}&state={state}", headers=HTML)
    assert resp.status_code == 401
    assert "nicht bestätigt" in resp.text
    assert _quellen(application.state.settings.db_path) == {}


def test_plattform_bei_rueckkehr_nicht_erreichbar(oidc, platform):
    c, application = oidc
    _resp, state, _nonce = _beginnen(c)
    platform.token_error = httpx.ConnectError("weg")
    resp = c.get(f"/login/callback?code={CODE}&state={state}", headers=HTML)
    assert resp.status_code == 503 and "nicht erreichbar" in resp.text
    assert _quellen(application.state.settings.db_path) == {}


def test_callback_ausserhalb_von_oidc_ist_404(tmp_path, monkeypatch):
    with _make_mode_client(tmp_path, monkeypatch, mode="none") as (c, _app):
        assert c.get("/login/callback?code=x&state=y", headers=HTML).status_code == 404


# --- 3.4: Abmelden -------------------------------------------------------------------------


def test_abmelden_leitet_zur_abmeldeseite_der_plattform(oidc, platform):
    c, application = oidc
    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    resp = c.post("/logout", headers={**EIGENE_HERKUNFT, **_cookie(sid)}, follow_redirects=False)
    # 200-Seite mit Meta-Refresh statt 303 (D8): form-action 'self' bliebe sonst im Weg.
    assert resp.status_code == 200
    assert "location" not in resp.headers
    ziel = ISSUER + "end-session/"
    assert f'<meta http-equiv="refresh" content="0;url={ziel}"' in resp.text
    assert f'href="{ziel}"' in resp.text
    assert "id_token_hint" not in resp.text
    # Die Richtlinie bleibt unverändert, die Plattform wird nicht als Formularziel erlaubt.
    csp = resp.headers["content-security-policy"]
    assert "form-action 'self'" in csp and "login.example.test" not in csp
    assert application.state.repo.get_web_session(sid) is None
    assert c.get("/auth/status", headers=_cookie(sid)).status_code == 401


def test_abmelden_ohne_erreichbare_plattform_zeigt_eigene_seite(oidc, platform):
    c, application = oidc
    platform.discovery_error = httpx.ConnectError("weg")
    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    resp = c.post("/logout", headers={**EIGENE_HERKUNFT, **_cookie(sid)}, follow_redirects=False)
    assert resp.status_code == 200
    assert "Abgemeldet" in resp.text and 'href="/login"' in resp.text
    assert "http-equiv" not in resp.text
    assert application.state.repo.get_web_session(sid) is None


def test_abmelden_ohne_end_session_endpoint_zeigt_eigene_seite(oidc, platform):
    c, application = oidc
    platform.end_session = None
    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    resp = c.post("/logout", headers={**EIGENE_HERKUNFT, **_cookie(sid)}, follow_redirects=False)
    assert resp.status_code == 200 and "Abgemeldet" in resp.text
    assert "http-equiv" not in resp.text and 'href="/login"' in resp.text


def test_abmelden_maskiert_das_ziel_der_plattform(oidc, platform):
    c, application = oidc
    platform.end_session = ISSUER + 'end-session/?a=1&b="2"><x'
    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    resp = c.post("/logout", headers={**EIGENE_HERKUNFT, **_cookie(sid)}, follow_redirects=False)
    assert resp.status_code == 200
    assert "<x" not in resp.text and "a=1&amp;b=&#34;2&#34;&gt;&lt;x" in resp.text


def test_abmelden_steht_auf_jeder_seite(oidc):
    c, application = oidc
    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    for pfad in ("/", "/invoices"):
        seite = c.get(pfad, headers={**HTML, **_cookie(sid)}, follow_redirects=False)
        assert seite.status_code == 200, pfad
        assert 'action="/logout"' in seite.text and "Abmelden" in seite.text, pfad


# --- 3.5: Protokoll ------------------------------------------------------------------------


def _eigenes_protokoll(caplog) -> str:
    """Protokollzeilen von Lector und die ausgehenden Aufrufe an die Plattform. Die
    Zugriffszeilen des Testclients (httpx, eingehende Anfragen) gehören nicht dazu; die von
    uvicorn deckt `test_zugriffsprotokoll_kuerzt_die_rueckkehr` ab."""
    return "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("lector") or "login.example.test" in r.getMessage()
    )


GEHEIMES = (CODE, CLIENT_SECRET, "zugang-geheim", GEHEIMNIS)


def test_protokoll_der_browser_anmeldung_ohne_geheimnisse(oidc, platform, caplog):
    c, _ = oidc
    caplog.set_level(logging.INFO)
    _resp, state, nonce = _beginnen(c)
    id_token = _token(nonce=nonce)
    platform.id_token = id_token
    c.get(f"/login/callback?code={CODE}&state={state}", follow_redirects=False)
    text = _eigenes_protokoll(caplog)
    assert "sascha" in text and "erfolgreich" in text
    for geheim in (*GEHEIMES, id_token, state, nonce):
        assert geheim not in text


def test_protokoll_der_fehlschlaege_ohne_geheimnisse(oidc, platform, caplog):
    c, _ = oidc
    caplog.set_level(logging.INFO)
    _resp, state, _nonce = _beginnen(c)
    falsch = _token(nonce="fremde-nonce")
    platform.id_token = falsch
    c.get(f"/login/callback?code={CODE}&state={state}")
    c.get(f"/login/callback?code={CODE}&state=erfunden")
    assert "fehlgeschlagen" in _eigenes_protokoll(caplog)
    assert "abgewiesen" in _eigenes_protokoll(caplog)
    for geheim in (*GEHEIMES, falsch):
        assert geheim not in _eigenes_protokoll(caplog)


# --- 4.1 bis 4.3: vermittelte App-Anmeldung ------------------------------------------------


def _app_beginnen(c, challenge=CHALLENGE, **extra):
    query = httpx.QueryParams({"challenge": challenge, **extra})
    return c.get(f"/api/v1/login/start?{query}", headers=LAN, follow_redirects=False)


def _app_anmelden(c, platform, username="sascha"):
    """Start (über die LAN-Adresse), Rückkehr; liefert den Einmalcode."""
    start = _app_beginnen(c)
    assert start.status_code == 302, start.text
    query = parse_qs(urlsplit(start.headers["location"]).query)
    platform.id_token = _token(nonce=query["nonce"][0], preferred_username=username)
    back = c.get(f"/login/callback?code={CODE}&state={query['state'][0]}", follow_redirects=False)
    assert back.status_code == 302, back.text
    assert "set-cookie" not in back.headers
    ziel = urlsplit(back.headers["location"])
    assert f"{ziel.scheme}://{ziel.netloc}" == APP_ZIEL
    return parse_qs(ziel.query)["code"][0]


def _einloesen(c, code, verifier=VERIFIER):
    return c.post("/api/v1/login/exchange", json={"code": code, "verifier": verifier})


def test_erfolgreiche_anmeldung_der_app(oidc, platform):
    c, application = oidc
    start = _app_beginnen(c)
    assert start.status_code == 302
    assert start.headers["location"].startswith(
        "https://login.example.test/application/o/authorize/?"
    )
    assert len(application.state.pending_logins) == 1
    code = _app_anmelden(c, platform)
    assert len(code) >= 43  # 256 bit, base64url
    antwort = _einloesen(c, code)
    assert antwort.status_code == 200, antwort.text
    daten = antwort.json()
    assert daten["username"] == "sascha" and daten["token"]
    kopf = {"Authorization": f"Bearer {daten['token']}"}
    assert c.get("/api/v1/documents", headers=kopf).status_code == 200
    assert c.get("/auth/status", headers=kopf).status_code == 204
    assert _quellen(application.state.settings.db_path) == {"sascha": "oidc"}


def test_app_start_lehnt_fremde_rueckkehradresse_ab(oidc, platform):
    c, _ = oidc
    for wert in ("https://boese.example/x", "boese://anmeldung"):
        resp = _app_beginnen(c, redirect_uri=wert)
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "invalid_request"
        assert "location" not in resp.headers
    assert _app_beginnen(c, redirect_uri=APP_ZIEL).status_code == 302
    assert not any("boese" in str(r.url) for r in platform.calls)


@pytest.mark.parametrize("challenge", ["", "kurz", "a" * 44, "a" * 42 + "+"])
def test_app_start_prueft_das_challenge_format(oidc, challenge):
    c, application = oidc
    resp = _app_beginnen(c, challenge=challenge)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_request"
    assert len(application.state.pending_logins) == 0
    assert c.get("/api/v1/login/start", headers=LAN).status_code == 400


def _fehler_rueckkehr(resp) -> str:
    """Prüft, dass die Antwort eine Fehler-Rückkehr an die App ist, und liefert den Grund."""
    assert resp.status_code == 302, resp.text
    ziel = urlsplit(resp.headers["location"])
    assert f"{ziel.scheme}://{ziel.netloc}" == APP_ZIEL
    query = parse_qs(ziel.query)
    assert list(query) == ["error"]
    return query["error"][0]


def test_app_start_ohne_plattform_kehrt_mit_fehler_zur_app_zurueck(oidc, platform):
    c, application = oidc
    platform.discovery_error = httpx.ConnectError("weg")
    resp = _app_beginnen(c)
    assert _fehler_rueckkehr(resp) == "platform_unavailable"
    assert len(application.state.pending_logins) == 0


def test_app_start_ungueltige_challenge_bleibt_400_json(oidc):
    c, _ = oidc
    resp = _app_beginnen(c, challenge="kurz")
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "invalid_request"


def test_app_start_wird_je_ip_gedrosselt(oidc, platform):
    c, application = oidc
    for _ in range(10):
        assert _app_beginnen(c).status_code == 302
    assert len(application.state.pending_logins) == 10
    resp = _app_beginnen(c)
    assert _fehler_rueckkehr(resp) == "throttled"
    assert len(application.state.pending_logins) == 10


def test_start_drosselung_zaehlt_je_ip_und_laeuft_ab():
    from app.oidc_flow import StartThrottle

    uhr = [0.0]
    drossel = StartThrottle(clock=lambda: uhr[0])
    assert all(drossel.allow("1.1.1.1") for _ in range(10))
    assert not drossel.allow("1.1.1.1")
    assert drossel.allow("2.2.2.2")  # andere IP unberührt
    uhr[0] = 601
    assert drossel.allow("1.1.1.1")


def test_voller_pending_speicher_weist_neue_starts_ab_und_verdraengt_nichts(oidc, platform):
    c, application = oidc
    pending = application.state.pending_logins
    erste = _app_beginnen(c)
    erster_state = parse_qs(urlsplit(erste.headers["location"]).query)["state"][0]
    for i in range(999):
        assert pending.add(f"fremd{i}", PendingLogin("n", "v", CHALLENGE))
    assert len(pending) == 1000
    resp = _app_beginnen(c)
    assert _fehler_rueckkehr(resp) == "throttled"
    assert len(pending) == 1000
    assert erster_state in pending._store  # der älteste Eintrag wurde nicht verdrängt


def test_voller_codespeicher_weist_die_anmeldung_ab_und_verdraengt_nichts(oidc, platform):
    c, application = oidc
    codes = application.state.login_codes
    for i in range(1000):
        code, _ = codes.issue(f"sid{i}", CHALLENGE)
        assert code is not None
    start = _app_beginnen(c)
    query = parse_qs(urlsplit(start.headers["location"]).query)
    platform.id_token = _token(nonce=query["nonce"][0])
    back = c.get(f"/login/callback?code={CODE}&state={query['state'][0]}", follow_redirects=False)
    assert _fehler_rueckkehr(back) == "failed"
    assert len(codes) == 1000
    assert _quellen(application.state.settings.db_path) == {}  # keine Sitzung ohne Schlüssel


def test_app_rueckkehr_ist_einmalig_und_ohne_pending_ein_fehler(oidc, platform):
    c, application = oidc
    start = _app_beginnen(c)
    query = parse_qs(urlsplit(start.headers["location"]).query)
    platform.id_token = _token(nonce=query["nonce"][0])
    url = f"/login/callback?code={CODE}&state={query['state'][0]}"
    assert c.get(url, follow_redirects=False).status_code == 302
    zweit = c.get(url, follow_redirects=False)
    assert zweit.status_code == 400
    assert len(application.state.login_codes) == 1


def test_app_ablehnung_der_plattform_kehrt_mit_denied_zurueck(oidc, platform):
    c, application = oidc
    start = _app_beginnen(c)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    resp = c.get(f"/login/callback?error=access_denied&state={state}", follow_redirects=False)
    assert _fehler_rueckkehr(resp) == "denied"
    assert "set-cookie" not in resp.headers
    assert len(application.state.pending_logins) == 0
    assert _quellen(application.state.settings.db_path) == {}


def test_app_rueckkehr_mit_ungueltigem_token_kehrt_mit_failed_zurueck(oidc, platform):
    c, application = oidc
    start = _app_beginnen(c)
    query = parse_qs(urlsplit(start.headers["location"]).query)
    platform.id_token = _token(nonce="falsche-nonce")
    resp = c.get(f"/login/callback?code={CODE}&state={query['state'][0]}", follow_redirects=False)
    assert _fehler_rueckkehr(resp) == "failed"
    assert _quellen(application.state.settings.db_path) == {}


def test_app_rueckkehr_ohne_code_oder_mit_abgelehntem_code_ist_failed(oidc, platform):
    c, _ = oidc
    for versuch in range(2):
        start = _app_beginnen(c)
        query = parse_qs(urlsplit(start.headers["location"]).query)
        if versuch == 0:
            url = f"/login/callback?state={query['state'][0]}"
        else:
            platform.token_status = 400
            url = f"/login/callback?code={CODE}&state={query['state'][0]}"
        assert _fehler_rueckkehr(c.get(url, follow_redirects=False)) == "failed"


def test_app_rueckkehr_mit_nicht_erreichbarer_plattform(oidc, platform):
    c, _ = oidc
    start = _app_beginnen(c)
    query = parse_qs(urlsplit(start.headers["location"]).query)
    platform.token_error = httpx.ConnectError("weg")
    resp = c.get(f"/login/callback?code={CODE}&state={query['state'][0]}", follow_redirects=False)
    assert _fehler_rueckkehr(resp) == "platform_unavailable"


def test_abgefangener_code_ohne_nachweis(oidc, platform):
    c, application = oidc
    code = _app_anmelden(c, platform)
    falsch = _einloesen(c, code, verifier="x" * 64)
    assert falsch.status_code == 401
    assert falsch.json()["error"]["code"] == "invalid_credentials"
    assert "fehlgeschlagen" in falsch.json()["error"]["message"]
    # Der Code ist verbraucht, auch der echte Nachweis hilft nicht mehr.
    assert _einloesen(c, code).status_code == 401
    assert _quellen(application.state.settings.db_path) == {}


def test_code_zweimal_eingeloest(oidc, platform):
    c, _ = oidc
    code = _app_anmelden(c, platform)
    assert _einloesen(c, code).status_code == 200
    zweit = _einloesen(c, code)
    assert zweit.status_code == 401
    assert zweit.json()["error"]["code"] == "invalid_credentials"


def test_abgelaufener_code(oidc, platform):
    c, application = oidc
    uhr = [1000.0]
    application.state.login_codes = LoginCodes(clock=lambda: uhr[0])
    code = _app_anmelden(c, platform)
    uhr[0] += CODE_TTL + 1
    antwort = _einloesen(c, code)
    assert antwort.status_code == 401
    assert antwort.json()["error"]["code"] == "invalid_credentials"
    assert _quellen(application.state.settings.db_path) == {}  # Sitzung ohne Schlüssel geräumt


def test_unbekannter_code_und_fehlende_felder(oidc):
    c, _ = oidc
    assert _einloesen(c, "gibt-es-nicht").status_code == 401
    assert c.post("/api/v1/login/exchange", json={"code": "x"}).status_code == 422
    ohne_json = c.post("/api/v1/login/exchange", data={"code": "x", "verifier": "y"})
    assert ohne_json.status_code == 415


def test_app_anmeldung_im_modus_none_ist_404(tmp_path, monkeypatch):
    with _make_mode_client(tmp_path, monkeypatch, mode="none") as (c, _app):
        start = c.get(f"/api/v1/login/start?challenge={CHALLENGE}")
        assert start.status_code == 404 and start.json()["error"]["code"] == "not_found"
        exchange = c.post("/api/v1/login/exchange", json={"code": "x", "verifier": "y"})
        assert exchange.status_code == 404 and exchange.json()["error"]["code"] == "not_found"


def test_app_ueber_die_adresse_im_lokalen_netz(oidc, platform):
    """Szenario „App über die Adresse im lokalen Netz“: Start und Einlösung gehen an den
    LAN-Host, nur die Rückkehr der Plattform an die öffentliche Adresse; der Schlüssel gilt
    danach am LAN-Host."""
    c, application = oidc
    start = c.get(f"/api/v1/login/start?challenge={CHALLENGE}", headers=LAN, follow_redirects=False)
    assert start.status_code == 302
    query = parse_qs(urlsplit(start.headers["location"]).query)
    # Die Redirect-URI stammt aus LECTOR_PUBLIC_URL, nicht aus dem Host der Anfrage.
    assert query["redirect_uri"] == [OEFFENTLICH + "/login/callback"]
    platform.id_token = _token(nonce=query["nonce"][0])
    back = c.get(f"/login/callback?code={CODE}&state={query['state'][0]}", follow_redirects=False)
    assert back.status_code == 302 and "set-cookie" not in back.headers
    code = parse_qs(urlsplit(back.headers["location"]).query)["code"][0]
    antwort = c.post(
        "/api/v1/login/exchange", headers=LAN, json={"code": code, "verifier": VERIFIER}
    )
    assert antwort.status_code == 200, antwort.text
    kopf = {**LAN, "Authorization": f"Bearer {antwort.json()['token']}"}
    assert c.get("/api/v1/documents", headers=kopf).status_code == 200
    assert c.get("/auth/status", headers=kopf).status_code == 204


def test_selbstauskunft_im_modus_oidc(oidc):
    c, _ = oidc
    resp = c.get("/api/info")
    assert resp.status_code == 200 and resp.json()["auth_mode"] == "oidc"
    text = resp.text.lower()
    assert "login.example.test" not in text and "lector-client" not in text
    assert set(resp.json()) == {"service", "api_version", "auth_mode"}


def test_passwort_anmeldung_im_modus_oidc_ist_404(oidc, platform):
    c, _ = oidc
    anmeldung = {"username": "sascha", "password": "pw"}
    # Der Pfad ist kein offener Pfad mehr: ohne Sitzung greift die Zugangsprüfung (401).
    ohne = c.post("/api/v1/login", json=anmeldung)
    assert ohne.status_code == 401 and ohne.json()["error"]["code"] == "not_authenticated"
    token = _einloesen(c, _app_anmelden(c, platform)).json()["token"]
    resp = c.post("/api/v1/login", json=anmeldung, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code in (404, 405)
    assert "token" not in resp.text


def test_app_logout_beendet_nur_die_sitzung_des_schluessels(oidc, platform):
    c, application = oidc
    code = _app_anmelden(c, platform)
    token = _einloesen(c, code).json()["token"]
    kopf = {"Authorization": f"Bearer {token}"}
    assert c.post("/api/v1/logout", headers=kopf).status_code == 204
    assert c.get("/api/v1/documents", headers=kopf).status_code == 401


def test_protokoll_der_app_anmeldung_ohne_geheimnisse(oidc, platform, caplog):
    c, _ = oidc
    caplog.set_level(logging.INFO)
    code = _app_anmelden(c, platform)
    _einloesen(c, code, verifier="x" * 64)  # abgewiesen
    code2 = _app_anmelden(c, platform)
    token = _einloesen(c, code2).json()["token"]
    text = _eigenes_protokoll(caplog)
    assert "sascha" in text and "eingelöst" in text and "abgewiesen" in text
    for geheim in (*GEHEIMES, code, code2, token, VERIFIER, CHALLENGE):
        assert geheim not in text


# --- Speicher mit Lebensdauer --------------------------------------------------------------


def test_ttl_store_laeuft_ab_und_ist_begrenzt():
    uhr = [0.0]
    store: TtlStore[str] = TtlStore(10, max_entries=3, clock=lambda: uhr[0])
    for i in range(4):
        store.put(f"k{i}", f"w{i}")
    assert len(store) == 3 and store.pop("k0") is None  # ältester verdrängt
    assert store.pop("k1") == "w1" and store.pop("k1") is None  # einmalig
    uhr[0] = 11
    assert "k2" not in store and store.pop("k2") is None
    assert store.purge() == ["w3"] or len(store) == 0


def test_pending_logins_gelten_zehn_minuten_und_hoechstens_tausend():
    uhr = [0.0]
    pending = PendingLogins(clock=lambda: uhr[0])
    angenommen = [pending.add(f"s{i}", PendingLogin("n", "v", CHALLENGE)) for i in range(1005)]
    assert len(pending) == 1000 and angenommen == [True] * 1000 + [False] * 5
    # Voll: nichts wird verdrängt, die neuen Einträge werden abgewiesen.
    assert pending.take("s0") is not None and pending.take("s1004") is None
    uhr[0] = PENDING_TTL + 1
    assert pending.take("s999") is None
    assert pending.add("neu", PendingLogin("n", "v", CHALLENGE))  # abgelaufene weichen


def test_zugriffsprotokoll_kuerzt_die_rueckkehr():
    import app.main as main

    filtr = main._RedactCallbackQuery()

    def zeile(pfad):
        record = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            '%s - "%s %s HTTP/%s" %d',
            ("1.2.3.4:5", "GET", pfad, "1.1", 302),
            None,
        )
        filtr.filter(record)
        return record.getMessage()

    gekuerzt = zeile(f"/login/callback?code={CODE}&state=abc")
    assert CODE not in gekuerzt and "state=abc" not in gekuerzt and "/login/callback" in gekuerzt
    assert "/documents?q=x" in zeile("/documents?q=x")  # andere Pfade unverändert
