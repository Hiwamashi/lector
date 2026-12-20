"""OpenID-Connect-Client für die Plattform-Anmeldung (Change plattform-anmeldung, D1–D3, D7).

Lector ist vertraulicher Client (Authorization Code + PKCE S256). Das Modul bietet nur die
Bausteine: Discovery (1 h im Speicher), Authorize-URL mit `state`/`nonce`/PKCE, Tausch des
Codes und Prüfung des ID-Tokens (nur RS256/ES256; `iss`, `aud`, `exp`, `iat`, `nonce`; JWKS
wird bei unbekanntem `kid` einmal neu geladen). Routen, Cookies und Sitzungen liegen
bewusst außerhalb.

Vom ID-Token wertet das Modul nur `sub` und `preferred_username` aus (`email_verified` wird
nicht geprüft, D7). Plattform-Schlüssel werden weder gespeichert noch protokolliert: Es gibt
weder `refresh_token` noch `offline_access`, das Ergebnis eines Tauschs ist allein die
`Identity`. Das Modul schreibt nichts ins Protokoll.

Fehler: `PlatformUnreachable` (Transportfehler, Zeitüberschreitung, Serverfehler, unlesbare
Antwort) ist von `InvalidLogin` (Plattform lehnt den Code ab oder das Token ist ungültig)
unterscheidbar; beide erben von `OidcError`.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus, urlencode

import httpx
from authlib.common.security import generate_token
from authlib.jose import JsonWebKey, JsonWebToken
from authlib.jose.errors import JoseError
from authlib.oauth2.rfc7636 import create_s256_code_challenge

SCOPE = "openid profile email"
# Nur asymmetrische Verfahren: HS256 (mit dem Client-Secret als Schlüssel) und `none` sind
# ausgeschlossen. Die Plattform signiert mit RS256.
ALLOWED_ALGORITHMS = ("RS256", "ES256")
CACHE_SECONDS = 3600
# Schlägt die Discovery fehl, wird der Fehler 30 s lang ohne neuen Netzaufruf erneut gemeldet
# (sonst ließe jede Anfrage bei einem Ausfall die Zeitüberschreitung von neuem laufen).
NEGATIVE_CACHE_SECONDS = 30
HTTP_TIMEOUT = 10.0
# Toleranz für Uhrenabweichung zwischen NAS und Plattform (exp, iat).
CLOCK_LEEWAY = 60


class OidcError(Exception):
    """Basis der Fehler dieses Moduls."""


class PlatformUnreachable(OidcError):
    """Die Plattform antwortet nicht brauchbar (nicht erreichbar, Zeitüberschreitung,
    Serverfehler, unlesbare Antwort)."""


class InvalidLogin(OidcError):
    """Die Anmeldung ist ungültig: Code abgelehnt oder ID-Token verletzt eine Prüfung."""


@dataclass(frozen=True)
class AuthorizationRequest:
    """Eine begonnene Anmeldung: `url` für die Weiterleitung, der Rest gehört in den Zustand
    des Aufrufers (Cookie bzw. Speicher) und kommt beim Tausch wieder zum Einsatz."""

    url: str
    state: str
    nonce: str
    code_verifier: str


@dataclass(frozen=True)
class Identity:
    """Ergebnis einer gültigen Anmeldung."""

    username: str  # `preferred_username`
    subject: str  # `sub`


def _b64url_json(segment: str) -> Any:
    padded = segment + "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))


class OidcClient:
    """Schmale, testbare Schnittstelle zur Plattform.

    `transport` erlaubt Tests mit `httpx.MockTransport`. `clock` liefert Sekunden (monoton)
    für die Cache-Dauer; die Gültigkeit der Token-Zeiten prüft authlib gegen die Systemzeit.
    """

    def __init__(
        self,
        issuer: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        timeout: float = HTTP_TIMEOUT,
    ) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self._client_secret = client_secret
        self.redirect_uri = redirect_uri
        self._transport = transport
        self._clock = clock
        self._timeout = timeout
        self._discovery: dict[str, Any] | None = None
        self._discovery_at = 0.0
        self._discovery_error: str | None = None
        self._discovery_error_at = 0.0
        self._jwks: dict[str, Any] | None = None
        self._jwks_at = 0.0

    @classmethod
    def from_settings(
        cls, settings: Any, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> OidcClient:
        return cls(
            settings.oidc_issuer,
            settings.oidc_client_id,
            settings.oidc_client_secret,
            settings.oidc_redirect_uri,
            transport=transport,
        )

    # ---- HTTP ---------------------------------------------------------------------------

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._transport, timeout=self._timeout, follow_redirects=False
        )

    async def _get_json(self, url: str) -> dict[str, Any]:
        try:
            async with self._http() as http:
                response = await http.get(url, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise PlatformUnreachable(f"{url} nicht erreichbar ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise PlatformUnreachable(f"{url} antwortet mit Status {response.status_code}")
        try:
            data = response.json()
        except ValueError:
            raise PlatformUnreachable(f"{url} liefert kein JSON") from None
        if not isinstance(data, dict):
            raise PlatformUnreachable(f"{url} liefert kein JSON-Objekt")
        return data

    # ---- Discovery und JWKS ---------------------------------------------------------------

    def _fresh(self, loaded_at: float) -> bool:
        return self._clock() - loaded_at < CACHE_SECONDS

    async def discovery(self) -> dict[str, Any]:
        """Lädt die Discovery-Daten (bei Bedarf, danach eine Stunde aus dem Speicher)."""
        if self._discovery is not None and self._fresh(self._discovery_at):
            return self._discovery
        if (
            self._discovery_error is not None
            and self._clock() - self._discovery_error_at < NEGATIVE_CACHE_SECONDS
        ):
            raise PlatformUnreachable(self._discovery_error)
        try:
            return await self._load_discovery()
        except PlatformUnreachable as exc:
            self._discovery_error = str(exc)
            self._discovery_error_at = self._clock()
            raise

    async def _load_discovery(self) -> dict[str, Any]:
        url = self.issuer.rstrip("/") + "/.well-known/openid-configuration"
        data = await self._get_json(url)
        if str(data.get("issuer", "")).rstrip("/") != self.issuer.rstrip("/"):
            # Ohne Geheimnisse (Aussteller sind öffentlich); der Aufrufer protokolliert den Grund.
            raise PlatformUnreachable(
                "issuer passt nicht zur Konfiguration "
                f"(erwartet {self.issuer!r}, Discovery nennt {str(data.get('issuer'))[:200]!r})"
            )
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not isinstance(data.get(key), str) or not data[key]:
                raise PlatformUnreachable(f"Discovery enthält kein {key}")
        self._discovery = data
        self._discovery_at = self._clock()
        self._discovery_error = None
        return data

    async def end_session_endpoint(self) -> str | None:
        """Abmeldeseite der Plattform (`None`, wenn die Discovery keine nennt). Ist die
        Plattform nicht erreichbar, wirft die Methode `PlatformUnreachable`."""
        value = (await self.discovery()).get("end_session_endpoint")
        return value if isinstance(value, str) and value else None

    async def _jwks_keys(self, *, force: bool = False) -> dict[str, Any]:
        if not force and self._jwks is not None and self._fresh(self._jwks_at):
            return self._jwks
        jwks = await self._get_json((await self.discovery())["jwks_uri"])
        if not isinstance(jwks.get("keys"), list):
            raise PlatformUnreachable("JWKS enthält keine Schlüsselliste")
        self._jwks = jwks
        self._jwks_at = self._clock()
        return jwks

    @staticmethod
    def _select_key(jwks: dict[str, Any], kid: str | None) -> dict[str, Any] | None:
        keys = [k for k in jwks["keys"] if isinstance(k, dict)]
        if kid is None:
            return keys[0] if len(keys) == 1 else None
        for key in keys:
            if key.get("kid") == kid:
                return key
        return None

    # ---- Anmeldung beginnen -----------------------------------------------------------------

    async def authorization_request(self) -> AuthorizationRequest:
        """Baut die Weiterleitung zur Plattform: neue `state`, `nonce` und PKCE-Paar (S256).

        Wirft `PlatformUnreachable`, wenn die Discovery nicht geladen werden kann."""
        endpoint = (await self.discovery())["authorization_endpoint"]
        state = generate_token(32)
        nonce = generate_token(32)
        verifier = generate_token(64)
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "scope": SCOPE,
                "state": state,
                "nonce": nonce,
                "code_challenge": create_s256_code_challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
        separator = "&" if "?" in endpoint else "?"
        return AuthorizationRequest(
            url=f"{endpoint}{separator}{query}", state=state, nonce=nonce, code_verifier=verifier
        )

    # ---- Code tauschen ---------------------------------------------------------------------

    def _client_auth(self, discovery: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
        """`(Formularfelder, Header)` der Client-Authentifizierung gemäß Discovery:
        `client_secret_basic` (Standard nach RFC 6749), sonst `client_secret_post`."""
        methods = discovery.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if "client_secret_basic" in methods or "client_secret_post" not in methods:
            raw = f"{quote_plus(self.client_id)}:{quote_plus(self._client_secret)}"
            credentials = base64.b64encode(raw.encode("utf-8")).decode("ascii")
            return {}, {"Authorization": f"Basic {credentials}"}
        return {"client_id": self.client_id, "client_secret": self._client_secret}, {}

    async def exchange_code(self, code: str, code_verifier: str, nonce: str) -> Identity:
        """Tauscht den Code gegen das ID-Token und prüft es. Liefert die `Identity`.

        `PlatformUnreachable`: Transportfehler, Zeitüberschreitung oder Serverfehler.
        `InvalidLogin`: die Plattform lehnt den Code ab oder das Token ist ungültig."""
        discovery = await self.discovery()
        fields, headers = self._client_auth(discovery)
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "code_verifier": code_verifier,
            **fields,
        }
        try:
            async with self._http() as http:
                response = await http.post(
                    discovery["token_endpoint"],
                    data=form,
                    headers={"Accept": "application/json", **headers},
                )
        except httpx.HTTPError as exc:
            raise PlatformUnreachable(
                f"Token-Endpunkt nicht erreichbar ({type(exc).__name__})"
            ) from None
        if response.status_code >= 500:
            raise PlatformUnreachable(f"Token-Endpunkt antwortet mit {response.status_code}")
        if response.status_code != 200:
            # Nur der Status, nie der Körper: Er könnte Code oder Geheimnisse spiegeln.
            raise InvalidLogin(f"Token-Endpunkt lehnt den Code ab ({response.status_code})")
        try:
            payload = response.json()
        except ValueError:
            raise PlatformUnreachable("Token-Endpunkt liefert kein JSON") from None
        id_token = payload.get("id_token") if isinstance(payload, dict) else None
        if not isinstance(id_token, str) or not id_token:
            raise InvalidLogin("Antwort enthält kein ID-Token")
        # Zugangs- und Erneuerungsschlüssel der Antwort bleiben unbeachtet (D2, D7).
        return await self.verify_id_token(id_token, nonce)

    # ---- ID-Token prüfen -------------------------------------------------------------------

    async def verify_id_token(self, id_token: str, nonce: str) -> Identity:
        """Prüft Signatur (RS256/ES256, Schlüssel per JWKS), `iss`, `aud`, `exp`, `iat`
        und `nonce`. Bei unbekanntem `kid` wird die JWKS einmal neu geladen."""
        try:
            segments = id_token.split(".")
            if len(segments) != 3:
                raise ValueError("kein JWS in Compact-Form")
            header = _b64url_json(segments[0])
        except (ValueError, UnicodeError):
            raise InvalidLogin("ID-Token ist nicht lesbar") from None
        if not isinstance(header, dict) or header.get("alg") not in ALLOWED_ALGORITHMS:
            raise InvalidLogin("ID-Token nutzt kein zulässiges Signaturverfahren")
        kid = header.get("kid")
        kid = kid if isinstance(kid, str) else None

        key = self._select_key(await self._jwks_keys(), kid)
        if key is None:
            key = self._select_key(await self._jwks_keys(force=True), kid)
        if key is None:
            raise InvalidLogin("Signaturschlüssel des ID-Tokens ist unbekannt")

        jwt = JsonWebToken(list(ALLOWED_ALGORITHMS))
        try:
            claims = jwt.decode(
                id_token,
                JsonWebKey.import_key(key),
                claims_options={"exp": {"essential": True}, "iat": {"essential": True}},
            )
            claims.validate(leeway=CLOCK_LEEWAY)
        except (JoseError, ValueError, TypeError, KeyError):
            raise InvalidLogin("ID-Token ist ungültig (Signatur oder Gültigkeit)") from None

        if str(claims.get("iss", "")).rstrip("/") != self.issuer.rstrip("/"):
            raise InvalidLogin("ID-Token stammt von einem anderen Aussteller")
        audience = claims.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if self.client_id not in audiences:
            raise InvalidLogin("ID-Token ist nicht für Lector ausgestellt")
        if len(audiences) > 1 and claims.get("azp") != self.client_id:
            raise InvalidLogin("ID-Token nennt einen anderen autorisierten Empfänger")
        if not nonce or claims.get("nonce") != nonce:
            raise InvalidLogin("ID-Token gehört nicht zu dieser Anmeldung (nonce)")
        username, subject = claims.get("preferred_username"), claims.get("sub")
        if not isinstance(username, str) or not username.strip():
            raise InvalidLogin("ID-Token enthält keinen Nutzernamen")
        if not isinstance(subject, str) or not subject:
            raise InvalidLogin("ID-Token enthält kein sub")
        return Identity(username=username.strip(), subject=subject)
