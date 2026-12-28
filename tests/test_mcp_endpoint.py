"""MCP-Endpunkt /mcp: Hülle (Rate-Limit, Token), Middleware-Ausnahme, Schalter (Change
agenten-mcp-zugang, Aufgaben 2.1 und 2.2)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel
from test_web_auth import EIGENE_HERKUNFT, HTML, _login, _make_client

from app.mcp import tokens
from app.mcp.ratelimit import TokenBucketLimiter
from app.mcp.registry import REGISTRY, ToolDef, ToolOutput

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "0"},
    },
}


@pytest.fixture
def mcp_client(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURE_AGENT_MCP", "true")
    with _make_client(tmp_path, monkeypatch) as pair:
        yield pair


def _token(application, *, tier=0, name="Testagent", valid_days=90, now=None):
    return tokens.create_token(
        application.state.repo,
        name=name,
        tier=tier,
        created_by="sascha",
        valid_days=valid_days,
        now=now,
    )


def _post(client, token=None, body=INIT, **headers):
    h = {**MCP_HEADERS, **headers}
    if token is not None:
        h["Authorization"] = token
    return client.post("/mcp", json=body, headers=h)


def _ist_einheitlich_401(resp):
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert resp.json() == {"error": "unauthorized"}


# ---- Zugang ------------------------------------------------------------------


def test_ohne_token_401_auch_ohne_sitzung(mcp_client):
    c, _ = mcp_client
    _ist_einheitlich_401(_post(c))


def test_falsches_token_401(mcp_client):
    c, _ = mcp_client
    _ist_einheitlich_401(_post(c, "Bearer lec_mcp_" + "x" * 43))
    _ist_einheitlich_401(_post(c, "Bearer irgendwas"))


def test_widerrufenes_token_401(mcp_client):
    c, application = mcp_client
    record, value = _token(application)
    assert _post(c, f"Bearer {value}").status_code == 200
    application.state.repo.revoke_agent_token(record.id, revoked_by="sascha")
    _ist_einheitlich_401(_post(c, f"Bearer {value}"))


def test_abgelaufenes_token_401(mcp_client):
    c, application = mcp_client
    _, value = _token(application, valid_days=30, now=datetime.now(UTC) - timedelta(days=31))
    _ist_einheitlich_401(_post(c, f"Bearer {value}"))


def test_cookie_sitzung_statt_token_401(mcp_client):
    c, _ = mcp_client
    assert _login(c).status_code == 200
    _ist_einheitlich_401(_post(c))


def test_app_schluessel_statt_token_401(mcp_client):
    c, application = mcp_client
    from app.auth import sign_app_token

    sid = application.state.repo.create_web_session("sascha", auth_source="oidc")
    key = sign_app_token(application.state.session_secret, sid)
    _ist_einheitlich_401(_post(c, f"Bearer {key}"))


def test_db_fehler_ergibt_dieselbe_401(mcp_client, monkeypatch):
    c, application = mcp_client
    _, value = _token(application)

    def kaputt(*a, **k):
        raise RuntimeError("db weg")

    monkeypatch.setattr(application.state.repo, "get_agent_token_by_hash", kaputt)
    _ist_einheitlich_401(_post(c, f"Bearer {value}"))


def test_gueltiges_token_initialize(mcp_client):
    c, application = mcp_client
    record, value = _token(application)
    for header in (f"Bearer {value}", value):  # mit und ohne "Bearer "
        resp = _post(c, header)
        assert resp.status_code == 200, resp.text
        assert resp.json()["result"]["serverInfo"]["name"] == "lector"
    assert application.state.repo.get_agent_token(record.id).last_used_at is not None


def test_get_und_delete_mit_token_405_ohne_token_401(mcp_client):
    c, application = mcp_client
    _, value = _token(application)
    auth = {"Authorization": f"Bearer {value}"}
    assert c.get("/mcp", headers={**MCP_HEADERS, **auth}).status_code == 405
    assert c.delete("/mcp", headers={**MCP_HEADERS, **auth}).status_code == 405
    assert c.get("/mcp", headers=MCP_HEADERS).status_code == 401
    assert c.delete("/mcp", headers=MCP_HEADERS).status_code == 401


def test_rate_limit_429_vor_token_pruefung(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURE_AGENT_MCP", "true")
    monkeypatch.setenv("AGENT_MCP_RATE_PER_MINUTE", "1")
    monkeypatch.setenv("AGENT_MCP_RATE_BURST", "2")
    with _make_client(tmp_path, monkeypatch) as (c, application):
        _, value = _token(application)
        assert _post(c, f"Bearer {value}").status_code == 200
        assert _post(c).status_code == 401  # zweiter Platz, ohne Token
        limited = _post(c, f"Bearer {value}")  # selbst ein gültiges Token wird gebremst
        assert limited.status_code == 429
        assert int(limited.headers["retry-after"]) >= 1


def test_auth_mode_none_mit_feature_verlangt_token(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURE_AGENT_MCP", "true")
    with _make_client(tmp_path, monkeypatch, mode="none") as (c, application):
        _ist_einheitlich_401(_post(c))
        _, value = _token(application)
        assert _post(c, f"Bearer {value}").status_code == 200


def test_feature_aus_404_und_manager_nicht_gestartet(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURE_AGENT_MCP", "false")
    with _make_client(tmp_path, monkeypatch) as (c, application):
        assert application.state.mcp is None
        assert _post(c).status_code == 404
        assert c.get("/mcp").status_code == 404


# ---- Middleware-Ausnahme (2.1) -------------------------------------------------


def test_nur_exakter_pfad_ist_offen(mcp_client):
    c, _ = mcp_client
    assert _post(c).status_code == 401  # erreicht die Hülle (401 mit Bearer-Header)
    for pfad in ("/mcpx", "/mcp-test", "/mcp/", "/invoices"):
        resp = c.get(pfad, headers=HTML, follow_redirects=False)
        assert resp.status_code == 303, pfad
        assert resp.headers["location"].startswith("/login")
    assert c.post("/mcpx", headers=EIGENE_HERKUNFT, follow_redirects=False).status_code in (
        303,
        401,
    )


def test_erkennungspfade_404_ohne_umleitung_in_allen_modi(tmp_path, monkeypatch):
    pfade = (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/.well-known/oauth-authorization-server/mcp",
    )
    for mode, feature in (("oidc", "true"), ("oidc", "false"), ("none", "true")):
        monkeypatch.setenv("FEATURE_AGENT_MCP", feature)
        with _make_client(tmp_path / f"{mode}{feature}", monkeypatch, mode=mode) as (c, _):
            for pfad in pfade:
                resp = c.get(pfad, headers=HTML, follow_redirects=False)
                assert resp.status_code == 404, (mode, feature, pfad)


def test_agenten_token_an_app_schnittstelle_401(mcp_client):
    c, application = mcp_client
    _, value = _token(application, tier=2)
    resp = c.get("/api/v1/invoices", headers={"Authorization": f"Bearer {value}"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "not_authenticated"
    page = c.get(
        "/invoices",
        headers={**HTML, "Authorization": f"Bearer {value}"},
        follow_redirects=False,
    )
    assert page.status_code == 303


def test_agenten_token_an_app_schnittstelle_ohne_anmeldung_wie_zuvor(tmp_path, monkeypatch):
    """AUTH_MODE=none: Middleware durchlässig, das Token verschafft nichts Zusätzliches."""
    monkeypatch.setenv("FEATURE_AGENT_MCP", "true")
    with _make_client(tmp_path, monkeypatch, mode="none") as (c, application):
        _, value = _token(application)
        ohne = c.get("/api/v1/invoices")
        mit = c.get("/api/v1/invoices", headers={"Authorization": f"Bearer {value}"})
        assert mit.status_code == ohne.status_code


def test_load_app_session_nimmt_kein_agenten_token(mcp_client):
    from app.auth import load_app_session

    _, application = mcp_client
    _, value = _token(application)
    assert load_app_session(value, application.state.session_secret, application.state.repo) == {}


# ---- Werkzeuge über HTTP (Stufe/Feature je Token) --------------------------------


class _Leer(BaseModel):
    pass


@pytest.fixture
def dummy_werkzeuge():
    async def handler(ctx, args):
        return ToolOutput(text=f"hallo {ctx.actor}", structured={"tier": ctx.token.tier})

    namen = []
    for name, tier, kind in (("dummy_lesen", 0, "read"), ("dummy_aendern", 1, "write")):
        REGISTRY.register(ToolDef(name, tier, "Testwerkzeug.", _Leer, kind, handler))
        namen.append(name)
    yield
    for name in namen:
        REGISTRY.unregister(name)


def _rpc(c, value, method, params=None, id_=2):
    body = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}
    return _post(c, f"Bearer {value}", body)


def test_tools_list_und_call_ueber_http(mcp_client, dummy_werkzeuge):
    c, application = mcp_client
    _, stufe0 = _token(application, tier=0, name="Lesend")
    _, stufe1 = _token(application, tier=1, name="Aendernd")

    namen0 = [t["name"] for t in _rpc(c, stufe0, "tools/list").json()["result"]["tools"]]
    namen1 = [t["name"] for t in _rpc(c, stufe1, "tools/list").json()["result"]["tools"]]
    assert "dummy_lesen" in namen0 and "dummy_aendern" not in namen0
    assert {"dummy_lesen", "dummy_aendern"} <= set(namen1)

    ok = _rpc(c, stufe1, "tools/call", {"name": "dummy_aendern", "arguments": {}}).json()
    assert ok["result"]["content"][0]["text"] == "hallo agent:Aendernd"
    assert ok["result"]["structuredContent"] == {"tier": 1}
    zu_hoch = _rpc(c, stufe0, "tools/call", {"name": "dummy_aendern", "arguments": {}}).json()
    assert zu_hoch["result"]["isError"] is True
    assert "Stufe 1" in zu_hoch["result"]["content"][0]["text"]
    protokoll = application.state.repo.list_agent_calls()
    assert {(p.actor, p.tool, p.outcome) for p in protokoll} == {
        ("agent:Aendernd", "dummy_aendern", "ok"),
        ("agent:Lesend", "dummy_aendern", "abgelehnt"),
    }


# ---- Rate-Limiter (Einheit) ------------------------------------------------------


def test_token_bucket_burst_nachfuellen_und_verdraengen():
    zeit = [0.0]
    limiter = TokenBucketLimiter(60, 3, clock=lambda: zeit[0], max_entries=2)
    assert [limiter.allow("a") for _ in range(4)] == [True, True, True, False]
    zeit[0] = 1.0  # 60/min = 1 Platz je Sekunde
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False
    limiter.allow("b")
    limiter.allow("c")  # verdrängt den ältesten (a)
    assert len(limiter) == 2
    assert limiter.allow("a") is True  # a startet wieder mit vollem Eimer
