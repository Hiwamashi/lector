"""OIDC-Client der Plattform-Anmeldung (Change plattform-anmeldung, Task 3.1).

Die Plattform wird mit `httpx.MockTransport` nachgestellt, das ID-Token mit einem im Test
erzeugten RSA-Schlüssel signiert.
"""

from __future__ import annotations

import base64
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from authlib.jose import JsonWebKey, JsonWebToken
from authlib.oauth2.rfc7636 import create_s256_code_challenge

from app.oidc import (
    InvalidLogin,
    OidcClient,
    PlatformUnreachable,
)

ISSUER = "https://login.example.test/application/o/lector/"
CLIENT_ID = "lector-client"
SECRET = "test-geheimnis-nicht-echt"
REDIRECT = "https://lector.example.test/login/callback"
NONCE = "nonce-123"
CODE = "code-abc-geheim"
KID = "schluessel-1"


def _rsa_key(kid: str = KID):
    return JsonWebKey.generate_key("RSA", 2048, is_private=True, options={"kid": kid})


KEY = _rsa_key()
OTHER_KEY = _rsa_key()


def _jwks(*keys) -> dict:
    return {"keys": [k.as_dict(is_private=False) for k in keys]}


def _token(key=KEY, *, alg="RS256", kid=KID, **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "sub": "sub-4711",
        "preferred_username": "sascha",
        "nonce": NONCE,
        "iat": now,
        "exp": now + 300,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    header = {"alg": alg, "kid": kid}
    return JsonWebToken([alg]).encode(header, claims, key).decode()


class Plattform:
    """Nachgestellte Plattform; `calls` protokolliert die Anfragen."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.jwks = _jwks(KEY)
        self.id_token: str | None = None
        self.auth_methods: list[str] | None = ["client_secret_basic", "client_secret_post"]
        self.end_session: str | None = ISSUER + "end-session/"
        self.discovery_status = 200
        self.token_status = 200
        self.token_error: Exception | None = None
        self.discovery_error: Exception | None = None
        self.token_body_extra: dict = {}

    def count(self, suffix: str) -> int:
        return sum(1 for r in self.calls if r.url.path.endswith(suffix))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            if self.discovery_error:
                raise self.discovery_error
            if self.discovery_status != 200:
                return httpx.Response(self.discovery_status, text="Fehler")
            doc = {
                "issuer": ISSUER,
                "authorization_endpoint": "https://login.example.test/application/o/authorize/",
                "token_endpoint": "https://login.example.test/application/o/token/",
                "jwks_uri": ISSUER + "jwks/",
            }
            if self.auth_methods is not None:
                doc["token_endpoint_auth_methods_supported"] = self.auth_methods
            if self.end_session:
                doc["end_session_endpoint"] = self.end_session
            return httpx.Response(200, json=doc)
        if path.endswith("/jwks/"):
            return httpx.Response(200, json=self.jwks)
        if path.endswith("/token/"):
            if self.token_error:
                raise self.token_error
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_grant"})
            body = {"access_token": "zugang-geheim", "token_type": "Bearer"}
            body["id_token"] = self.id_token or _token()
            body.update(self.token_body_extra)
            return httpx.Response(200, json=body)
        return httpx.Response(404)


@pytest.fixture
def platform():
    return Plattform()


class Uhr:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def uhr():
    return Uhr()


@pytest.fixture
def client(platform, uhr):
    return OidcClient(
        ISSUER,
        CLIENT_ID,
        SECRET,
        REDIRECT,
        transport=httpx.MockTransport(platform.handler),
        clock=uhr,
    )


# ---- Discovery -------------------------------------------------------------------------


async def test_discovery_wird_eine_stunde_zwischengespeichert(client, platform, uhr):
    await client.discovery()
    await client.discovery()
    assert platform.count("openid-configuration") == 1
    uhr.now += 3599
    await client.discovery()
    assert platform.count("openid-configuration") == 1
    uhr.now += 2
    await client.discovery()
    assert platform.count("openid-configuration") == 2


async def test_discovery_mit_fremdem_aussteller_wird_abgewiesen(client, platform):
    original = platform.handler

    def handler(request):
        response = original(request)
        if request.url.path.endswith("openid-configuration") and response.status_code == 200:
            data = response.json()
            data["issuer"] = "https://fremd.example.test/"
            return httpx.Response(200, json=data)
        return response

    client._transport = httpx.MockTransport(handler)
    with pytest.raises(PlatformUnreachable):
        await client.discovery()


async def test_discovery_nicht_erreichbar(client, platform):
    platform.discovery_error = httpx.ConnectError("verbindung abgelehnt")
    with pytest.raises(PlatformUnreachable):
        await client.discovery()
    with pytest.raises(PlatformUnreachable):
        await client.authorization_request()


async def test_fehlgeschlagene_discovery_wird_30_sekunden_zwischengespeichert(
    client, platform, uhr
):
    platform.discovery_error = httpx.ConnectError("weg")
    with pytest.raises(PlatformUnreachable) as erster:
        await client.discovery()
    assert platform.count("openid-configuration") == 1
    # Innerhalb von 30 s derselbe Fehler ohne neuen Netzaufruf, auch wenn die Plattform
    # inzwischen antworten würde.
    platform.discovery_error = None
    uhr.now += 29
    with pytest.raises(PlatformUnreachable) as zweiter:
        await client.discovery()
    with pytest.raises(PlatformUnreachable):
        await client.authorization_request()
    assert platform.count("openid-configuration") == 1
    assert str(zweiter.value) == str(erster.value)
    # Danach wird neu geladen; der Erfolg beendet die Sperre.
    uhr.now += 2
    assert (await client.discovery())["issuer"] == ISSUER
    assert platform.count("openid-configuration") == 2


async def test_fehlgeschlagene_discovery_wird_nach_ablauf_erneut_versucht(client, platform, uhr):
    platform.discovery_status = 503
    with pytest.raises(PlatformUnreachable):
        await client.discovery()
    uhr.now += 31
    with pytest.raises(PlatformUnreachable):
        await client.discovery()
    assert platform.count("openid-configuration") == 2


async def test_discovery_mit_serverfehler_gilt_als_nicht_erreichbar(client, platform):
    platform.discovery_status = 503
    with pytest.raises(PlatformUnreachable):
        await client.discovery()


async def test_end_session_endpoint(client, platform):
    assert await client.end_session_endpoint() == ISSUER + "end-session/"
    platform.end_session = None
    fresh = OidcClient(
        ISSUER, CLIENT_ID, SECRET, REDIRECT, transport=httpx.MockTransport(platform.handler)
    )
    assert await fresh.end_session_endpoint() is None


# ---- Authorize-URL -----------------------------------------------------------------------


async def test_authorize_url_enthaelt_state_nonce_und_pkce(client):
    req = await client.authorization_request()
    parts = urlsplit(req.url)
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
        "https://login.example.test/application/o/authorize/"
    )
    assert query["response_type"] == "code"
    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == REDIRECT
    assert query["scope"] == "openid profile email"
    assert query["state"] == req.state
    assert query["nonce"] == req.nonce
    assert query["code_challenge_method"] == "S256"
    assert query["code_challenge"] == create_s256_code_challenge(req.code_verifier)
    assert len(req.code_verifier) >= 43
    assert SECRET not in req.url
    assert "offline_access" not in req.url


async def test_jede_anmeldung_bekommt_frische_zufallswerte(client):
    a, b = await client.authorization_request(), await client.authorization_request()
    assert len({a.state, b.state}) == 2
    assert len({a.nonce, b.nonce}) == 2
    assert len({a.code_verifier, b.code_verifier}) == 2


# ---- Code tauschen, gültiges Token ------------------------------------------------------------


async def test_gueltiges_token_liefert_nutzername_und_sub(client, platform):
    identity = await client.exchange_code(CODE, "verifier-xyz", NONCE)
    assert identity.username == "sascha"
    assert identity.subject == "sub-4711"

    token_call = next(r for r in platform.calls if r.url.path.endswith("/token/"))
    form = {k: v[0] for k, v in parse_qs(token_call.content.decode()).items()}
    assert form["grant_type"] == "authorization_code"
    assert form["code"] == CODE
    assert form["code_verifier"] == "verifier-xyz"
    assert form["redirect_uri"] == REDIRECT
    # client_secret_basic (Standard): Geheimnis nur im Header, nicht im Formular.
    assert "client_secret" not in form
    expected = base64.b64encode(f"{CLIENT_ID}:{SECRET}".encode()).decode()
    assert token_call.headers["authorization"] == f"Basic {expected}"


async def test_client_secret_post_wenn_nur_das_angeboten_wird(platform, uhr):
    platform.auth_methods = ["client_secret_post"]
    client = OidcClient(
        ISSUER,
        CLIENT_ID,
        SECRET,
        REDIRECT,
        transport=httpx.MockTransport(platform.handler),
        clock=uhr,
    )
    await client.exchange_code(CODE, "v", NONCE)
    token_call = next(r for r in platform.calls if r.url.path.endswith("/token/"))
    form = {k: v[0] for k, v in parse_qs(token_call.content.decode()).items()}
    assert form["client_id"] == CLIENT_ID
    assert form["client_secret"] == SECRET
    assert "authorization" not in token_call.headers


async def test_audience_als_liste_mit_azp_ist_gueltig(client, platform):
    platform.id_token = _token(aud=[CLIENT_ID, "andere"], azp=CLIENT_ID)
    assert (await client.exchange_code(CODE, "v", NONCE)).username == "sascha"


# ---- Ungültige ID-Tokens ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "token_factory",
    [
        pytest.param(lambda: _token(OTHER_KEY), id="falsche-signatur"),
        pytest.param(lambda: _token(iss="https://fremd.example.test/"), id="fremder-iss"),
        pytest.param(lambda: _token(aud="anderer-client"), id="fremde-aud"),
        pytest.param(lambda: _token(aud=[CLIENT_ID, "x"]), id="mehrere-aud-ohne-azp"),
        pytest.param(
            lambda: _token(exp=int(time.time()) - 600, iat=int(time.time()) - 900),
            id="abgelaufen",
        ),
        pytest.param(lambda: _token(exp=None), id="ohne-exp"),
        pytest.param(lambda: _token(iat=None), id="ohne-iat"),
        pytest.param(lambda: _token(iat=int(time.time()) + 3600), id="iat-in-der-zukunft"),
        pytest.param(lambda: _token(nonce="falsche-nonce"), id="falsche-nonce"),
        pytest.param(lambda: _token(nonce=None), id="ohne-nonce"),
        pytest.param(lambda: _token(preferred_username=None), id="ohne-nutzername"),
        pytest.param(lambda: _token(preferred_username="  "), id="leerer-nutzername"),
        pytest.param(lambda: _token(sub=None), id="ohne-sub"),
        pytest.param(lambda: "kein.jwt", id="kein-jwt"),
        pytest.param(lambda: "a.b.c", id="muell"),
    ],
)
async def test_ungueltiges_token_wird_abgewiesen(client, platform, token_factory):
    platform.id_token = token_factory()
    with pytest.raises(InvalidLogin):
        await client.exchange_code(CODE, "v", NONCE)


async def test_hs256_wird_abgewiesen_auch_mit_client_secret_als_schluessel(client, platform):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "sub": "s",
        "preferred_username": "sascha",
        "nonce": NONCE,
        "iat": now,
        "exp": now + 300,
    }
    token = JsonWebToken(["HS256"]).encode({"alg": "HS256", "kid": KID}, claims, SECRET).decode()
    platform.id_token = token
    with pytest.raises(InvalidLogin):
        await client.exchange_code(CODE, "v", NONCE)


async def test_alg_none_wird_abgewiesen(client, platform):
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    header = b64(b'{"alg":"none","kid":"%s"}' % KID.encode())
    body = b64(b'{"iss":"%s","aud":"%s","nonce":"%s"}' % (ISSUER.encode(), b"x", NONCE.encode()))
    platform.id_token = f"{header}.{body}."
    with pytest.raises(InvalidLogin):
        await client.exchange_code(CODE, "v", NONCE)


async def test_antwort_ohne_id_token(client, platform):
    platform.id_token = None
    original = platform.handler

    def handler(request):
        if request.url.path.endswith("/token/"):
            return httpx.Response(200, json={"access_token": "x"})
        return original(request)

    client._transport = httpx.MockTransport(handler)
    with pytest.raises(InvalidLogin):
        await client.exchange_code(CODE, "v", NONCE)


# ---- JWKS ---------------------------------------------------------------------------------------


async def test_jwks_wird_zwischengespeichert(client, platform):
    await client.exchange_code(CODE, "v", NONCE)
    await client.exchange_code(CODE, "v", NONCE)
    assert platform.count("/jwks/") == 1


async def test_unbekannte_kid_laedt_die_jwks_einmal_neu(client, platform):
    await client.exchange_code(CODE, "v", NONCE)
    assert platform.count("/jwks/") == 1

    neu = _rsa_key("schluessel-2")
    platform.jwks = _jwks(KEY, neu)
    platform.id_token = _token(neu, kid="schluessel-2")
    identity = await client.exchange_code(CODE, "v", NONCE)
    assert identity.username == "sascha"
    assert platform.count("/jwks/") == 2


async def test_dauerhaft_unbekannte_kid_laedt_nur_einmal_nach(client, platform):
    unbekannt = _rsa_key("gibt-es-nicht")
    platform.id_token = _token(unbekannt, kid="gibt-es-nicht")
    with pytest.raises(InvalidLogin):
        await client.exchange_code(CODE, "v", NONCE)
    assert platform.count("/jwks/") == 2  # erster Abruf plus ein Nachladen


async def test_jwks_nicht_erreichbar(client, platform):
    original = platform.handler

    def handler(request):
        if request.url.path.endswith("/jwks/"):
            return httpx.Response(502)
        return original(request)

    client._transport = httpx.MockTransport(handler)
    with pytest.raises(PlatformUnreachable):
        await client.exchange_code(CODE, "v", NONCE)


# ---- Token-Endpunkt: abgelehnt vs. nicht erreichbar ------------------------------------


async def test_abgelehnter_code_ist_ungueltig_nicht_unerreichbar(client, platform):
    platform.token_status = 400
    with pytest.raises(InvalidLogin) as info:
        await client.exchange_code(CODE, "v", NONCE)
    assert not isinstance(info.value, PlatformUnreachable)
    assert CODE not in str(info.value)
    assert SECRET not in str(info.value)


async def test_serverfehler_am_token_endpunkt_ist_unerreichbar(client, platform):
    platform.token_status = 503
    with pytest.raises(PlatformUnreachable):
        await client.exchange_code(CODE, "v", NONCE)


async def test_transportfehler_am_token_endpunkt_ist_unerreichbar(client, platform):
    platform.token_error = httpx.ReadTimeout("zu langsam")
    with pytest.raises(PlatformUnreachable):
        await client.exchange_code(CODE, "v", NONCE)


async def test_fehlertexte_enthalten_weder_code_noch_geheimnis(client, platform):
    platform.token_error = httpx.ConnectError(f"{CODE} {SECRET}")
    with pytest.raises(PlatformUnreachable) as info:
        await client.exchange_code(CODE, "v", NONCE)
    assert CODE not in str(info.value)
    assert SECRET not in str(info.value)


async def test_refresh_token_der_antwort_bleibt_unbeachtet(client, platform):
    platform.token_body_extra = {"refresh_token": "erneuerung-geheim"}
    identity = await client.exchange_code(CODE, "v", NONCE)
    assert not hasattr(identity, "refresh_token")
    assert "erneuerung-geheim" not in repr(identity)
