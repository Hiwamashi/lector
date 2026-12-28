"""Seite „Agenten-Zugänge“ unter /agenten (Change agenten-mcp-zugang, Aufgabe 4.1, D8)."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from test_mcp_endpoint import INIT, MCP_HEADERS
from test_web_auth import EIGENE_HERKUNFT, HTML, _login, _make_client

from app.auth import sign_app_token
from app.mcp import tokens

TOKEN_RE = re.compile(r"lec_mcp_[A-Za-z0-9_-]{43}")


@pytest.fixture
def agents(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURE_AGENT_MCP", "true")
    with _make_client(tmp_path, monkeypatch) as (c, application):
        assert _login(c).status_code == 200
        yield c, application


def _anlegen(c, name="Paperclip", stufe="1", gueltigkeit="90", bestaetigt="1"):
    return c.post(
        "/agenten/anlegen",
        data={"name": name, "stufe": stufe, "gueltigkeit": gueltigkeit, "bestaetigt": bestaetigt},
        headers={**HTML, **EIGENE_HERKUNFT},
    )


def test_anlegen_zeigt_wert_einmal_neuladen_nur_praefix(agents):
    c, application = agents
    resp = _anlegen(c)
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    treffer = TOKEN_RE.findall(resp.text)
    assert len(treffer) == 1 and resp.text.count(treffer[0]) == 1
    wert = treffer[0]
    prefix = wert[len("lec_mcp_") : len("lec_mcp_") + 8]

    liste = c.get("/agenten", headers=HTML)
    assert liste.status_code == 200
    assert wert not in liste.text
    assert f"lec_mcp_{prefix}" in liste.text
    assert "Paperclip" in liste.text and "aktiv" in liste.text
    assert application.state.repo.list_agent_tokens()[0].created_by == "sascha"


def test_wert_steht_nicht_im_log(agents, caplog):
    c, _ = agents
    with caplog.at_level("DEBUG"):
        wert = TOKEN_RE.findall(_anlegen(c).text)[0]
    assert wert not in caplog.text
    assert "Paperclip" in caplog.text


def test_name_vergeben_meldung_ohne_token(agents):
    c, application = agents
    assert _anlegen(c).status_code == 200
    resp = _anlegen(c)
    assert resp.status_code == 409
    assert "schon vergeben" in resp.text
    assert not TOKEN_RE.search(resp.text)
    assert len(application.state.repo.list_agent_tokens()) == 1


def test_unbegrenzt_hinweis_in_rueckfrage(agents):
    c, application = agents
    seite = c.get("/agenten", headers=HTML).text
    assert 'data-confirm-unlimited="Dieses Token läuft nie ab' in seite
    # Ohne JavaScript: Rückfrage des Servers, noch kein Token.
    resp = _anlegen(c, gueltigkeit="unbegrenzt", bestaetigt="")
    assert resp.status_code == 200
    assert "läuft nie ab" in resp.text
    assert not TOKEN_RE.search(resp.text)
    assert application.state.repo.list_agent_tokens() == []
    # Bestätigt: angelegt, ohne Ablauf.
    resp = _anlegen(c, gueltigkeit="unbegrenzt")
    assert TOKEN_RE.search(resp.text) and "läuft nicht ab" in resp.text
    assert application.state.repo.list_agent_tokens()[0].expires_at is None


def test_ungueltige_eingaben_legen_nichts_an(agents):
    c, application = agents
    assert _anlegen(c, name="  ").status_code == 422
    assert _anlegen(c, stufe="3").status_code == 422
    assert _anlegen(c, gueltigkeit="7").status_code == 422
    assert application.state.repo.list_agent_tokens() == []


def test_widerruf_status_und_mcp_401(agents):
    c, application = agents
    wert = TOKEN_RE.findall(_anlegen(c).text)[0]
    auth = {"Authorization": f"Bearer {wert}", **MCP_HEADERS}
    assert c.post("/mcp", json=INIT, headers=auth).status_code == 200
    token = application.state.repo.list_agent_tokens()[0]

    # Ohne Bestätigung nur die Rückfrage.
    resp = c.post(f"/agenten/{token.id}/widerrufen", headers={**HTML, **EIGENE_HERKUNFT})
    assert resp.status_code == 200 and "widerrufen?" in resp.text
    assert application.state.repo.get_agent_token(token.id).revoked_at is None

    resp = c.post(
        f"/agenten/{token.id}/widerrufen",
        data={"bestaetigt": "1"},
        headers={**HTML, **EIGENE_HERKUNFT},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    gespeichert = application.state.repo.get_agent_token(token.id)
    assert gespeichert.status() == "widerrufen" and gespeichert.revoked_by == "sascha"
    assert "widerrufen" in c.get("/agenten", headers=HTML).text
    assert c.post("/mcp", json=INIT, headers=auth).status_code == 401


def test_widerruf_unbekannte_id_404(agents):
    c, _ = agents
    resp = c.post(
        "/agenten/999/widerrufen", data={"bestaetigt": "1"}, headers={**HTML, **EIGENE_HERKUNFT}
    )
    assert resp.status_code == 404


def test_post_ohne_eigene_herkunft_403(agents):
    c, application = agents
    resp = c.post("/agenten/anlegen", data={"name": "X", "bestaetigt": "1"}, headers=HTML)
    assert resp.status_code == 403
    assert application.state.repo.list_agent_tokens() == []


def test_aufrufprotokoll_wird_angezeigt(agents):
    c, application = agents
    wert = TOKEN_RE.findall(_anlegen(c).text)[0]
    token = application.state.repo.list_agent_tokens()[0]
    application.state.repo.add_agent_call(
        token_id=token.id, actor="Paperclip", tool="archiv_suchen", outcome="ok"
    )
    seite = c.get("/agenten", headers=HTML).text
    assert "archiv_suchen" in seite and wert not in seite


def test_aufrufprotokoll_zeigt_zeit(agents):
    c, application = agents
    _anlegen(c)
    token = application.state.repo.list_agent_tokens()[0]
    application.state.repo.add_agent_call(
        token_id=token.id,
        actor="Paperclip",
        tool="set_paid",
        outcome="ok",
        now=datetime(2026, 7, 1, 10, 30, tzinfo=UTC),
    )
    seite = c.get("/agenten", headers=HTML).text
    assert "01.07.2026 12:30" in seite  # Europe/Berlin (Sommerzeit)


def test_name_zu_lang_oder_mehrzeilig_abgelehnt(agents):
    c, application = agents
    for name in ("x" * 65, "zwei\nZeilen"):
        resp = _anlegen(c, name=name)
        assert resp.status_code == 422 and "agenten-fehler" in resp.text
    assert application.state.repo.list_agent_tokens() == []
    assert 'maxlength="64"' in c.get("/agenten", headers=HTML).text


def test_stufenerklaerungen_stimmen_mit_werkzeugen(agents):
    c, _ = agents
    seite = c.get("/agenten", headers=HTML).text
    assert "als überwiesen markieren" in seite and "zum sevDesk-Export vormerken" in seite
    assert "Metadaten, Tags und Notizen" not in seite


def test_app_schluessel_403(agents):
    c, application = agents
    sid = application.state.repo.create_web_session("app-nutzer", auth_source="oidc")
    key = sign_app_token(application.state.session_secret, sid)
    headers = {"Authorization": f"Bearer {key}"}
    assert c.get("/agenten", headers=headers).status_code == 403
    assert c.post("/agenten/anlegen", data={"name": "X"}, headers=headers).status_code == 403
    assert application.state.repo.list_agent_tokens() == []


def test_ohne_sitzung_umleitung_zum_login(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURE_AGENT_MCP", "true")
    with _make_client(tmp_path, monkeypatch) as (c, _):
        resp = c.get("/agenten", headers=HTML, follow_redirects=False)
        assert resp.status_code == 303 and resp.headers["location"].startswith("/login")


def test_nav_eintrag_bei_feature_an(agents):
    c, _ = agents
    assert 'href="/agenten"' in c.get("/", headers=HTML).text


def test_feature_aus_404_und_kein_nav_eintrag(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURE_AGENT_MCP", "false")
    with _make_client(tmp_path, monkeypatch) as (c, application):
        assert _login(c).status_code == 200
        assert c.get("/agenten", headers=HTML).status_code == 404
        assert _anlegen(c).status_code == 404
        assert c.post(
            "/agenten/1/widerrufen", data={"bestaetigt": "1"}, headers={**HTML, **EIGENE_HERKUNFT}
        ).status_code == 404
        assert 'href="/agenten"' not in c.get("/", headers=HTML).text
        assert application.state.repo.list_agent_tokens() == []


def test_abgelaufen_wird_angezeigt(agents):
    from datetime import UTC, datetime, timedelta

    c, application = agents
    tokens.create_token(
        application.state.repo,
        name="Alt",
        tier=0,
        created_by="sascha",
        valid_days=30,
        now=datetime.now(UTC) - timedelta(days=60),
    )
    assert "abgelaufen" in c.get("/agenten", headers=HTML).text
