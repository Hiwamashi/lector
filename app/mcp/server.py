"""MCP-Server von Lector: Low-Level-`Server` plus zustandsloser Streamable-HTTP-Transport (D2).

`create_runtime` baut Server, Transport und Rate-Limiter; der Lifespan in `app/main.py` hält ihn
unter `app.state.mcp` und startet `runtime.manager.run()` einmal. Bei ausgeschaltetem Feature
gibt es keine Laufzeit, `/mcp` antwortet dann 404. Das SDK validiert Argumente nicht; das
übernimmt die Registry (Pydantic).
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .auth import TOKEN_SCOPE_KEY, McpEndpoint
from .ratelimit import TokenBucketLimiter
from .registry import (
    REGISTRY,
    ToolContext,
    ToolRegistry,
    call_tool,
    list_tools,
    load_tool_modules,
)

SERVER_NAME = "lector"
# Erkennungspfade (RFC 9728 / 8414): Lector bietet kein OAuth an, die Pfade antworten 404.
DISCOVERY_PATHS = (
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-authorization-server",
)
_ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


@dataclass
class McpRuntime:
    server: Server
    manager: StreamableHTTPSessionManager
    limiter: TokenBucketLimiter


def _server_version() -> str:
    try:
        return version("lector")
    except PackageNotFoundError:
        return "0"


def _context(ctx: Any) -> ToolContext | None:
    """Baut den Werkzeug-Kontext aus der HTTP-Anfrage; `None`, wenn kein Token im Scope steht."""
    request = getattr(ctx, "request", None)
    scope = getattr(request, "scope", None)
    if not scope:
        return None
    token = scope.get(TOKEN_SCOPE_KEY)
    state = getattr(scope.get("app"), "state", None)
    if token is None or state is None:
        return None
    return ToolContext(
        repo=state.repo, sync=state.sync, settings=state.settings, token=token
    )


def build_server(registry: ToolRegistry = REGISTRY) -> Server:
    async def on_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        tctx = _context(ctx)
        if tctx is None:
            return types.ListToolsResult(tools=[])
        return list_tools(registry, tctx.token, tctx.sync)

    async def on_call_tool(
        ctx: Any, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        tctx = _context(ctx)
        if tctx is None:
            return types.CallToolResult(
                content=[types.TextContent(text="Nicht angemeldet.")], is_error=True
            )
        return await call_tool(registry, params.name, params.arguments, tctx)

    return Server(
        SERVER_NAME,
        version=_server_version(),
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


def create_runtime(settings: Any, registry: ToolRegistry = REGISTRY) -> McpRuntime:
    if registry is REGISTRY:
        load_tool_modules()
    server = build_server(registry)
    manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)
    limiter = TokenBucketLimiter(
        settings.agent_mcp_rate_per_minute, settings.agent_mcp_rate_burst
    )
    return McpRuntime(server=server, manager=manager, limiter=limiter)


async def _discovery_not_found(request: Request) -> Response:
    return Response(status_code=404)


def mcp_routes() -> list[Route]:
    """`/mcp` (alle Methoden, die Hülle entscheidet) und die Erkennungspfade samt Anhang (404)."""
    routes = [Route("/mcp", McpEndpoint(), methods=_ALL_METHODS)]
    for prefix in DISCOVERY_PATHS:
        routes.append(
            Route(prefix + "{rest:path}", _discovery_not_found, methods=_ALL_METHODS)
        )
    return routes
