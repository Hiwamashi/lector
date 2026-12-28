"""Bausteine für die Anmeldung: Herkunftsprüfung, Sitzung und Zugangsprüfung.

Die Herkunftsprüfung ist reine Logik und isoliert testbar. Sitzung, Zugangsprüfung
und Schutz-Header sind reine ASGI-Middleware (kein ``BaseHTTPMiddleware``), damit der
SSE-Strom ``/events`` nicht gepuffert wird.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlsplit

from itsdangerous import BadSignature, TimestampSigner
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .mcp.tokens import TOKEN_PREFIX as AGENT_TOKEN_PREFIX
from .repository import WEB_SESSION_ABSOLUTE, WEB_SESSION_IDLE, WEB_SESSION_TS_FORMAT

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def origin_allowed(
    method: str, scheme: str, host: str, origin: str | None, referer: str | None
) -> bool:
    """Herkunftsprüfung für zustandsändernde Anfragen (Schutz vor Schwester-Subdomains).

    ``GET``/``HEAD``/``OPTIONS`` sind immer erlaubt. Sonst muss ``Origin`` (ersatzweise
    Schema+Host des ``Referer``) der eigenen Herkunft entsprechen; fehlen beide, wird abgelehnt.
    """
    if method.upper() in _SAFE_METHODS:
        return True
    own = f"{scheme}://{host}".lower()
    if origin is not None:
        if origin.strip().lower() == "null":
            return False
        return origin.strip().lower() == own
    if referer:
        parts = urlsplit(referer)
        if not parts.scheme or not parts.netloc:
            return False
        return f"{parts.scheme}://{parts.netloc}".lower() == own
    return False


SESSION_COOKIE = "lector_session"
SESSION_MAX_AGE = 30 * 24 * 3600  # 30 Tage, gleitend (bei jeder angemeldeten Antwort neu)
# `last_seen_at` höchstens einmal pro Minute je Sitzung schreiben (SSE/Fragment-Polling).
LAST_SEEN_WRITE_INTERVAL = timedelta(seconds=60)

# Rückkehr von der Plattform sowie Beginn und Einlösung der vermittelten App-Anmeldung
# (plattform-anmeldung D3, D4).
API_LOGIN_START_PATH = "/api/v1/login/start"
API_LOGIN_EXCHANGE_PATH = "/api/v1/login/exchange"
# Ohne Sitzung zugänglich (design.md D3). `/api/info` ist der offene Pfad der App-Schnittstelle
# (ios-app D3); dazu kommen die Pfade der Plattform-Anmeldung.
_OPEN_PATHS = {
    "/healthz",
    "/login",
    "/login/callback",
    "/api/info",
    API_LOGIN_START_PATH,
    API_LOGIN_EXCHANGE_PATH,
}
_OPEN_PREFIXES = ("/static/",)
# Agenten-Zugang (agenten-mcp-zugang D3): `/mcp` (exakt) und die OAuth-Erkennungspfade
# (mit Anhang) laufen ohne Sitzung durch die Middleware. Die Token-Prüfung macht die Hülle
# vor dem Transport (app/mcp/auth.py), die Erkennungspfade beantwortet eine Route mit 404.
_MCP_PATH = "/mcp"
_MCP_PREFIXES = (
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-authorization-server",
)
# Anmeldemodi (`AUTH_MODE`), in denen die Zugangsprüfung greift; `none` ist durchlässig.
AUTH_MODES = ("oidc",)

# Zugangsschlüssel der App (ios-app D2): dieselbe `sid` wie im Cookie, aber mit eigenem Salt
# signiert. Dadurch sind Cookie-Wert und Schlüssel nicht austauschbar.
APP_TOKEN_SALT = "lector-app-token"
# Die Einlösung des Einmalcodes ist von der Herkunftsprüfung ausgenommen (ios-app D3; ein Browser
# sendet sie nie selbst). Sie verlangt dafür `Content-Type: application/json`.
_ORIGIN_EXEMPT_PATHS = {API_LOGIN_EXCHANGE_PATH}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; "
        "style-src-attr 'unsafe-inline'; frame-ancestors 'none'; base-uri 'self'; "
        "form-action 'self'"
    ),
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def auth_context(scope: Scope) -> tuple[Any, str] | None:
    """Liefert ``(settings, secret)``, wenn die Anmeldung für diese App aktiv ist.

    Die App wird beim Import erzeugt, die Settings stehen aber erst im Lifespan fest. Die
    Middleware ist deshalb immer eingehängt und entscheidet pro Anfrage am ``app.state``
    (vom Lifespan gesetzt). Fehlt der Zustand (Start fehlgeschlagen) oder gilt
    ``AUTH_MODE=none``, ist sie vollständig durchlässig; im Anmeldemodus (``oidc``) gilt die
    Zugangsprüfung.
    """
    state = getattr(scope.get("app"), "state", None)
    settings = getattr(state, "settings", None)
    secret = getattr(state, "session_secret", None)
    if settings is None or not secret or settings.auth_mode not in AUTH_MODES:
        return None
    return settings, secret


def auth_active(request: Request) -> bool:
    return auth_context(request.scope) is not None


def safe_next(value: str | None) -> str:
    """Rücksprungziel: nur Pfade des eigenen Dienstes, sonst die Startseite.

    Anmelde- und Abmeldepfad sind als Ziel ausgeschlossen: Ein Rücksprung auf `/login`
    würde `next` bei jeder Umleitung weiter verschachteln.
    """
    if (
        value
        and value.startswith("/")
        and not value.startswith("//")
        and "\\" not in value
        and value.isprintable()
        and urlsplit(value).path not in ("/login", "/logout")
    ):
        return value
    return "/"


def _parse_ts(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, WEB_SESSION_TS_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def _session_from_sid(sid: str, repo: Any) -> dict[str, Any]:
    """Gleicht eine `sid` mit der Sitzungsliste ab und schreibt `last_seen_at` fort.

    Gemeinsamer Kern für Cookie und Zugangsschlüssel (design.md D10, ios-app D2): Über die
    Gültigkeit entscheidet allein die Zeile in ``web_sessions``. Ohne Zeile, nach 30 Tagen
    Leerlauf oder 90 Tagen seit der Anmeldung gilt die Anfrage als ohne Sitzung.
    Gültig: ``{"sid", "user"}``.
    """
    row = repo.get_web_session(sid)
    if row is None:
        return {}
    username, created_raw, seen_raw = row
    created, seen = _parse_ts(created_raw), _parse_ts(seen_raw)
    now = datetime.now(UTC)
    if (
        created is None
        or seen is None
        or now - seen > WEB_SESSION_IDLE
        or now - created > WEB_SESSION_ABSOLUTE
    ):
        return {}
    if now - seen > LAST_SEEN_WRITE_INTERVAL:
        repo.touch_web_session(sid, now)
    return {"sid": sid, "user": username}


def _load_session(request: Request, secret: str, repo: Any) -> dict[str, Any]:
    """Liest das Cookie und gleicht die `sid` mit der Sitzungsliste ab (design.md D10).

    Ohne gültige Signatur, ohne Zeile in ``web_sessions``, nach 30 Tagen Leerlauf oder
    90 Tagen seit der Anmeldung gilt die Anfrage als ohne Sitzung. Gültig: ``{"sid", "user"}``.
    """
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw or repo is None:
        return {}
    try:
        data = TimestampSigner(secret).unsign(raw.encode("utf-8"), max_age=SESSION_MAX_AGE)
        cookie = json.loads(base64.b64decode(data))
    except (BadSignature, ValueError):
        return {}
    sid = cookie.get("sid") if isinstance(cookie, dict) else None
    if not isinstance(sid, str) or not sid:
        return {}
    return _session_from_sid(sid, repo)


def sign_app_token(secret: str, sid: str) -> str:
    """Zugangsschlüssel der App für eine Sitzung (ios-app D2): die `sid`, signiert mit dem
    Sitzungsgeheimnis und dem eigenen Salt ``lector-app-token``."""
    return TimestampSigner(secret, salt=APP_TOKEN_SALT).sign(sid).decode("utf-8")


def load_app_session(token: str, secret: str, repo: Any) -> dict[str, Any]:
    """Prüft einen Zugangsschlüssel und lädt die zugehörige Sitzung (ios-app D2, D3).

    Die Signatur wird bewusst OHNE ``max_age`` geprüft: Die App erneuert den Schlüssel nie,
    über Gültigkeit und Laufzeit entscheidet allein ``web_sessions`` (30 Tage Leerlauf, 90
    Tage absolut, `touch` höchstens einmal pro Minute). Ein anderes Geheimnis, ein anderes
    Salt (z. B. ein Cookie-Wert) oder ein veränderter Wert ergibt eine Anfrage ohne Sitzung.
    """
    # Agenten-Tokens (lec_mcp_…) sind nie ein Zugangsschlüssel der App.
    if not token or repo is None or token.startswith(AGENT_TOKEN_PREFIX):
        return {}
    try:
        sid = (
            TimestampSigner(secret, salt=APP_TOKEN_SALT).unsign(token.encode("utf-8")).decode()
        )
    except (BadSignature, ValueError):
        return {}
    return _session_from_sid(sid, repo) if sid else {}


def bearer_token(request: Request) -> str | None:
    """Der Zugangsschlüssel aus ``Authorization: Bearer …`` oder ``None``, wenn der Header
    fehlt oder ein anderes Schema trägt. Ein leerer Schlüssel ergibt ``""`` (Header ist da,
    der Schlüssel aber ungültig)."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return value.strip()


def _cookie_header(value: str, *, secure: bool, max_age: int, expired: bool = False) -> str:
    parts = [f"{SESSION_COOKIE}={value}", "path=/", f"Max-Age={max_age}"]
    if expired:
        parts.append("expires=Thu, 01 Jan 1970 00:00:00 GMT")
    parts += ["httponly", "samesite=strict"]
    if secure:
        parts.append("secure")
    return "; ".join(parts)


class AuthMiddleware:
    """Signierte Sitzung (Cookie) plus Zugangs- und Herkunftsprüfung (design.md D1, D3, D5).

    Eigene Variante statt ``starlette.middleware.sessions.SessionMiddleware``: deren Secret
    muss beim Einhängen feststehen, hier kommt es erst aus dem Lifespan. Format und Verhalten
    sind ähnlich (``TimestampSigner``, base64-JSON, bei jeder angemeldeten Antwort neu
    signiert = gleitende Laufzeit), aber das Cookie trägt nur die ``sid``; gültig ist eine
    Sitzung nur, solange sie in ``web_sessions`` steht (D10). Die Sitzung liegt in
    ``scope["session"]`` (``user`` und ``sid``) und ist über ``request.session`` lesbar.

    Eine Anfrage mit ``Authorization: Bearer`` (App) ist eine eigene Weiche: Sitzung nur aus
    dem Zugangsschlüssel, keine Herkunftsprüfung, kein Cookie (ios-app D2, D3).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        ctx = auth_context(scope)
        if ctx is None:
            await self.app(scope, receive, send)
            return
        settings, secret = ctx
        if scope["type"] == "websocket":
            # Es gibt keine WebSockets; deny by default.
            await send({"type": "websocket.close", "code": 1008})
            return

        request = Request(scope)
        path = scope["path"]
        method = scope["method"]
        repo = getattr(scope["app"].state, "repo", None)

        # Agenten-Zugang: ohne Sitzung, ohne Herkunftsprüfung, ohne Cookie. Das Token prüft die
        # Hülle des Endpunkts; ein App-Schlüssel oder Cookie gilt dort nicht (D3).
        if path == _MCP_PATH or path.startswith(_MCP_PREFIXES):
            scope["session"] = {}
            await self.app(scope, receive, send)
            return

        # Weiche für den Zugangsschlüssel (ios-app D3): Die Sitzung kommt allein aus dem
        # Schlüssel, ein Cookie bleibt unbeachtet (auch bei ungültigem Schlüssel, kein
        # Rückfall). Keine Herkunftsprüfung — es gibt kein CORS, ein Browser darf einen
        # selbst gesetzten `Authorization`-Header an eine fremde Herkunft nicht senden —
        # und kein `Set-Cookie`.
        token = bearer_token(request)
        if token is not None:
            session = load_app_session(token, secret, repo)
            scope["session"] = session
            if not session.get("user") and not self._is_open(path):
                await self._deny(request, path, method)(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        # Die Einlösung des Einmalcodes ist von der Herkunftsprüfung ausgenommen; sie verlangt
        # dafür `Content-Type: application/json` (ios-app D3).
        if path not in _ORIGIN_EXEMPT_PATHS and not origin_allowed(
            method,
            request.url.scheme,
            request.headers.get("host", ""),
            request.headers.get("origin"),
            request.headers.get("referer"),
        ):
            if path.startswith("/api/") and SESSION_COOKIE not in request.cookies:
                # Eine App-Anfrage ganz ohne Sitzungsnachweis (kein Schlüssel, kein Cookie)
                # ist „nicht angemeldet“ (401, maschinenlesbar), nicht „falsche Herkunft“:
                # Es gibt keine Sitzung, die ein Dritter missbrauchen könnte. Mit Cookie
                # bleibt es beim 403.
                await self._deny(request, path, method)(scope, receive, send)
                return
            await Response("", status_code=403)(scope, receive, send)
            return

        had_cookie = SESSION_COOKIE in request.cookies
        session = _load_session(request, secret, repo)
        scope["session"] = session

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if session.get("sid"):
                    # Das Cookie trägt nur die sid; der Nutzername liegt serverseitig.
                    payload = base64.b64encode(json.dumps({"sid": session["sid"]}).encode("utf-8"))
                    signed = TimestampSigner(secret).sign(payload).decode("utf-8")
                    headers.append(
                        "Set-Cookie",
                        _cookie_header(
                            signed,
                            secure=settings.session_cookie_secure,
                            max_age=SESSION_MAX_AGE,
                        ),
                    )
                elif had_cookie:  # ungültiges, abgelaufenes oder abgemeldetes Cookie
                    headers.append(
                        "Set-Cookie",
                        _cookie_header(
                            "null",
                            secure=settings.session_cookie_secure,
                            max_age=0,
                            expired=True,
                        ),
                    )
            await send(message)

        if not session.get("user") and not self._is_open(path):
            await self._deny(request, path, method)(scope, receive, send_wrapper)
            return

        await self.app(scope, receive, send_wrapper)

    @staticmethod
    def _is_open(path: str) -> bool:
        return path in _OPEN_PATHS or path.startswith(_OPEN_PREFIXES)

    @staticmethod
    def _deny(request: Request, path: str, method: str) -> Response:
        if path.startswith("/api/"):
            # Die Schnittstelle antwortet maschinenlesbar und leitet nie um (ios-app D3, D5).
            return JSONResponse(
                {
                    "error": {
                        "code": "not_authenticated",
                        "message": "Nicht angemeldet. Bitte zuerst anmelden.",
                    }
                },
                status_code=401,
            )
        accept = request.headers.get("accept", "").lower()
        if (
            path.startswith("/fragment/")
            or path in ("/events", "/auth/status")
            or "text/html" not in accept
        ):
            return Response("", status_code=401)
        if method in _SAFE_METHODS:
            query = request.url.query
            target = path + (f"?{query}" if query else "")
            return Response(
                "", status_code=303, headers={"Location": f"/login?next={quote(target, safe='')}"}
            )
        # Formular-POST nach abgelaufener Sitzung: nicht wiederholen, bewusst neu auslösen.
        return Response("", status_code=303, headers={"Location": "/login"})


class SecurityHeadersMiddleware:
    """Setzt die Schutz-Header (design.md D7), sofern die Antwort sie nicht schon mitbringt.

    Reine ASGI-Middleware mit ``send``-Wrapper: Der Antwortkörper wird nicht angefasst, ein
    Strom wie ``/events`` bleibt ungepuffert.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_wrapper)
