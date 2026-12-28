"""ASGI-Hülle vor dem MCP-Transport (Change agenten-mcp-zugang, D3, D7).

Reihenfolge: Schalter (aus = 404) → Rate-Limit je Client-Adresse (429, vor jeder Token-Prüfung)
→ Token-Prüfung (401 mit `WWW-Authenticate: Bearer`, immer dieselbe Antwort) → Transport. Der
geprüfte Token-Datensatz steht unter `TOKEN_SCOPE_KEY` im `scope`. Die Hülle gilt für alle
Methoden; `GET`/`DELETE` mit gültigem Token beantwortet der Transport selbst mit 405.
"""

from __future__ import annotations

import logging

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import Receive, Scope, Send

from . import tokens

log = logging.getLogger("lector.mcp.auth")

TOKEN_SCOPE_KEY = "lector.agent_token"


def _unauthorized() -> Response:
    return JSONResponse(
        {"error": "unauthorized"},
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


class McpEndpoint:
    """Raw-ASGI-Endpunkt für `/mcp`; die Laufzeit (`app.state.mcp`) setzt der Lifespan."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        state = getattr(scope.get("app"), "state", None)
        runtime = getattr(state, "mcp", None)
        if runtime is None:  # Schalter aus oder Start nicht erfolgt
            await Response(status_code=404)(scope, receive, send)
            return

        client = scope.get("client")
        host = client[0] if client else "unbekannt"
        if not runtime.limiter.allow(host):
            await JSONResponse(
                {"error": "rate_limited"},
                status_code=429,
                headers={"Retry-After": str(runtime.limiter.retry_after())},
            )(scope, receive, send)
            return

        try:
            header = Request(scope).headers.get("authorization")
            record = tokens.verify_header(state.repo, header)
        except Exception as exc:  # fail-closed, ohne Einzelheiten nach außen
            log.warning("Token-Prüfung am Endpunkt fehlgeschlagen (%s)", type(exc).__name__)
            record = None
        if record is None:
            await _unauthorized()(scope, receive, send)
            return

        tokens.touch(state.repo, record)
        scope[TOKEN_SCOPE_KEY] = record
        await runtime.manager.handle_request(scope, receive, send)
