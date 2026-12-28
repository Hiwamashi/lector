"""Verträglichkeit des MCP-SDK (`mcp`) mit der vorhandenen Starlette/FastAPI-Umgebung.

Bestätigt die Annahmen aus openspec/changes/agenten-mcp-zugang/design.md (D2): zustandsloser
Low-Level-Server, Transport nur mit JSON-Antworten, eingehängt als ASGI-Unteranwendung.
"""

from contextlib import asynccontextmanager

import mcp_types as types
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.routing import Route

_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


async def _list_tools(ctx, params):
    return types.ListToolsResult(
        tools=[
            types.Tool(
                name="ping",
                description="Antwortet mit dem Wert des Headers X-Probe.",
                input_schema={"type": "object", "properties": {}},
                annotations=types.ToolAnnotations(read_only_hint=True),
            )
        ]
    )


async def _call_tool(ctx, params):
    if params.name != "ping":
        return types.CallToolResult(
            content=[types.TextContent(text="unbekannt")], is_error=True
        )
    # ctx.request ist die HTTP-Anfrage (Starlette) des laufenden Aufrufs.
    probe = ctx.request.headers.get("x-probe", "") if ctx.request is not None else ""
    return types.CallToolResult(
        content=[types.TextContent(text="pong")],
        structured_content={"probe": probe},
    )


def _make_app() -> FastAPI:
    server = Server("lector-test", on_list_tools=_list_tools, on_call_tool=_call_tool)
    manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)

    @asynccontextmanager
    async def lifespan(_app):
        async with manager.run():
            yield

    class McpAsgi:
        # Route behandelt Funktionen und Methoden als Request/Response-Handler; eine Klasse
        # mit __call__ wird dagegen als rohe ASGI-Anwendung eingehängt (kein 307 wie bei Mount).
        async def __call__(self, scope, receive, send):
            await manager.handle_request(scope, receive, send)

    app = FastAPI(lifespan=lifespan)
    app.router.routes.append(Route("/mcp", McpAsgi(), methods=["GET", "POST", "DELETE"]))
    return app


def _rpc(client: TestClient, method: str, params: dict | None = None, id_: int = 1, **kw):
    body = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers={**_HEADERS, **kw.get("headers", {})})


def test_initialize_liefert_server_info():
    with TestClient(_make_app()) as client:
        resp = _rpc(
            client,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
        )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["result"]["serverInfo"]["name"] == "lector-test"


def test_tools_list_und_call_ohne_sitzung():
    with TestClient(_make_app()) as client:
        listed = _rpc(client, "tools/list")
        assert listed.status_code == 200, listed.text
        tools = listed.json()["result"]["tools"]
        assert [t["name"] for t in tools] == ["ping"]
        assert tools[0]["annotations"]["readOnlyHint"] is True

        called = _rpc(
            client, "tools/call", {"name": "ping", "arguments": {}}, id_=2,
            headers={"X-Probe": "abc"},
        )
        assert called.status_code == 200, called.text
        result = called.json()["result"]
        assert result["content"][0]["text"] == "pong"
        assert result["structuredContent"] == {"probe": "abc"}

        unbekannt = _rpc(client, "tools/call", {"name": "nix", "arguments": {}}, id_=3)
        assert unbekannt.json()["result"]["isError"] is True


def test_get_und_delete_sind_zustandslos_405():
    with TestClient(_make_app()) as client:
        assert client.get("/mcp", headers=_HEADERS).status_code == 405
        assert client.delete("/mcp", headers=_HEADERS).status_code == 405
