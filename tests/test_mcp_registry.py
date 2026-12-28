"""Werkzeug-Registry (Change agenten-mcp-zugang, Aufgabe 3.1)."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, Field

from app.mcp import tokens
from app.mcp.registry import (
    FALLBACK_MESSAGE,
    FOREIGN_TEXT_NOTE,
    REGISTRY,
    ToolContext,
    ToolDef,
    ToolError,
    ToolOutput,
    ToolRegistry,
    call_tool,
    list_tools,
)
from app.repository import Repository


class _Id(BaseModel):
    invoice_id: int = Field(ge=1)


class _Leer(BaseModel):
    pass


@pytest.fixture
def repo(tmp_path):
    r = Repository(tmp_path / "lector.db")
    yield r
    r.close()


SYNC_AN = SimpleNamespace(enabled=True, sevdesk_enabled=True, view_enabled=True)
SYNC_AUS = SimpleNamespace(enabled=False, sevdesk_enabled=False, view_enabled=False)


def _token(repo, tier, name=None):
    # Namen müssen unter aktiven Tokens eindeutig sein; Standard ist "Frieda" je Aufruf neu.
    if name is None:
        name = "Frieda"
        if repo.list_agent_tokens():
            name = f"Frieda{len(repo.list_agent_tokens())}"
    return tokens.create_token(repo, name=name, tier=tier, created_by="sascha", valid_days=90)[0]


def _ctx(repo, tier, sync=SYNC_AN):
    return ToolContext(repo=repo, sync=sync, settings=SimpleNamespace(), token=_token(repo, tier))


def _registry():
    reg = ToolRegistry()

    async def ok(ctx, args):
        return ToolOutput(text="erledigt", structured={"id": args.invoice_id}, target="7")

    async def lesen(ctx, args):
        return ToolOutput(text="gelesen")

    async def abgelehnt(ctx, args):
        raise ToolError("Rechnung unbekannt.", target="9")

    async def kaputt(ctx, args):
        raise RuntimeError("geheimes-detail")

    reg.register(ToolDef("lesen", 0, "Liest.", _Leer, "read", lesen, foreign_text=True))
    reg.register(ToolDef("aendern", 1, "Ändert.", _Id, "write", ok))
    reg.register(ToolDef("ablehnen", 1, "Lehnt ab.", _Leer, "write", abgelehnt))
    reg.register(ToolDef("kaputt", 1, "Bricht.", _Leer, "write", kaputt))
    reg.register(
        ToolDef("export", 2, "Exportiert.", _Id, "destructive", ok, feature="sevdesk_export")
    )
    return reg


def _namen(reg, repo, tier, sync=SYNC_AN):
    return [t.name for t in list_tools(reg, _token(repo, tier), sync).tools]


def test_liste_je_stufe(repo):
    reg = _registry()
    assert _namen(reg, repo, 0) == ["lesen"]
    assert _namen(reg, repo, 1) == ["lesen", "aendern", "ablehnen", "kaputt"]
    assert _namen(reg, repo, 2) == ["lesen", "aendern", "ablehnen", "kaputt", "export"]


def test_feature_filter(repo):
    reg = _registry()
    assert "export" not in _namen(reg, repo, 2, SYNC_AUS)
    teil = SimpleNamespace(enabled=True, sevdesk_enabled=False, view_enabled=True)
    assert "export" not in _namen(reg, repo, 2, teil)


def test_feature_aus_aufruf_gilt_als_unbekannt(repo):
    reg = _registry()
    res = asyncio.run(call_tool(reg, "export", {"invoice_id": 1}, _ctx(repo, 2, SYNC_AUS)))
    assert res.is_error and "Unbekannt" in res.content[0].text


def test_feature_aus_stufe1_wird_abgelehnt_protokolliert(repo):
    reg = _registry()
    res = asyncio.run(call_tool(reg, "export", {"invoice_id": 1}, _ctx(repo, 2, SYNC_AUS)))
    assert res.is_error and "Unbekannt" in res.content[0].text
    calls = repo.list_agent_calls()
    assert [(c.tool, c.outcome) for c in calls] == [("export", "abgelehnt")]


def test_annotationen_und_schema(repo):
    reg = _registry()
    tools = {t.name: t for t in list_tools(reg, _token(repo, 2), SYNC_AN).tools}
    assert tools["lesen"].annotations.read_only_hint is True
    assert tools["aendern"].annotations.read_only_hint is False
    assert not tools["aendern"].annotations.destructive_hint
    assert tools["export"].annotations.destructive_hint is True
    assert tools["aendern"].input_schema["properties"]["invoice_id"]["minimum"] == 1
    assert tools["lesen"].description.endswith(FOREIGN_TEXT_NOTE)
    assert FOREIGN_TEXT_NOTE not in tools["aendern"].description


def test_aufruf_ok_protokolliert(repo):
    res = asyncio.run(call_tool(_registry(), "aendern", {"invoice_id": 7}, _ctx(repo, 1)))
    assert not res.is_error
    assert res.content[0].text == "erledigt"
    assert res.structured_content == {"id": 7}
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.actor, eintrag.tool, eintrag.outcome, eintrag.target) == (
        "agent:Frieda", "aendern", "ok", "7",
    )


def test_lesender_aufruf_nicht_protokolliert(repo):
    res = asyncio.run(call_tool(_registry(), "lesen", {}, _ctx(repo, 0)))
    assert not res.is_error
    assert repo.list_agent_calls() == []


def test_aufruf_ueber_stufe_abgelehnt_und_protokolliert(repo):
    res = asyncio.run(call_tool(_registry(), "export", {"invoice_id": 3}, _ctx(repo, 1)))
    assert res.is_error
    assert "erfordert Stufe 2" in res.content[0].text
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.tool, eintrag.outcome, eintrag.target) == ("export", "abgelehnt", "3")


def test_unbekanntes_werkzeug(repo):
    res = asyncio.run(call_tool(_registry(), "gibtsnicht", {}, _ctx(repo, 2)))
    assert res.is_error and "gibtsnicht" in res.content[0].text
    assert repo.list_agent_calls() == []


def test_validierungsfehler_kurz_deutsch_und_protokolliert(repo):
    res = asyncio.run(call_tool(_registry(), "aendern", {"invoice_id": "abc"}, _ctx(repo, 1)))
    assert res.is_error
    text = res.content[0].text
    assert text.startswith("Ungültige Eingabe (invoice_id")
    assert "abc" not in text  # kein Eingabewert in der Meldung
    (eintrag,) = repo.list_agent_calls()
    assert eintrag.outcome == "abgelehnt"
    fehlt = asyncio.run(call_tool(_registry(), "aendern", {}, _ctx(repo, 1)))
    assert fehlt.is_error


def test_tool_error_wird_abgelehnt_protokolliert(repo):
    res = asyncio.run(call_tool(_registry(), "ablehnen", {}, _ctx(repo, 1)))
    assert res.is_error and res.content[0].text == "Rechnung unbekannt."
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.outcome, eintrag.target) == ("abgelehnt", "9")


def test_unerwartete_ausnahme_feste_meldung_und_knappes_log(repo, caplog):
    with caplog.at_level(logging.WARNING, logger="lector.mcp.registry"):
        res = asyncio.run(call_tool(_registry(), "kaputt", {}, _ctx(repo, 1)))
    assert res.is_error and res.content[0].text == FALLBACK_MESSAGE
    assert "geheimes-detail" not in caplog.text
    for teil in ("kaputt", "agent:Frieda", "RuntimeError"):
        assert teil in caplog.text
    (eintrag,) = repo.list_agent_calls()
    assert eintrag.outcome == "fehler"
    assert "geheimes-detail" not in (eintrag.message or "")


def test_protokollfehler_stoert_aufruf_nicht(repo):
    ctx = _ctx(repo, 1)

    def kaputt(**kw):
        raise RuntimeError("db")

    ctx.repo = SimpleNamespace(add_agent_call=kaputt)
    res = asyncio.run(call_tool(_registry(), "aendern", {"invoice_id": 7}, ctx))
    assert not res.is_error


def test_registrierung_prueft_namen_stufe_feature_duplikat():
    reg = ToolRegistry()

    async def h(ctx, args):
        return ToolOutput(text="x")

    for name in ("list_tokens", "set_tier", "change_einstellung", "Stufe_setzen"):
        with pytest.raises(ValueError):
            reg.register(ToolDef(name, 0, "x", _Leer, "read", h))
    with pytest.raises(ValueError):
        reg.register(ToolDef("a", 3, "x", _Leer, "read", h))
    with pytest.raises(ValueError):
        reg.register(ToolDef("a", 0, "x", _Leer, "read", h, feature="gibtsnicht"))
    reg.register(ToolDef("a", 0, "x", _Leer, "read", h))
    with pytest.raises(ValueError):
        reg.register(ToolDef("a", 0, "x", _Leer, "read", h))


def test_kein_verwaltungswerkzeug_in_globaler_registry():
    from app.mcp.registry import load_tool_modules

    load_tool_modules()
    for tool in REGISTRY.all():
        assert not any(w in tool.name.lower() for w in ("token", "stufe", "einstellung"))
