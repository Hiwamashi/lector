"""Zustand und Hilfen der Plattform-Anmeldung (Change plattform-anmeldung, D3, D4).

Das Modul hält, was zwischen Beginn und Abschluss einer Anmeldung gespeichert werden muss:

- das signierte State-Cookie `lector_oidc` der Anmeldung im Browser (D3),
- die begonnenen App-Anmeldungen (`PendingLogins`, nach `state`) und die Einmalcodes
  (`LoginCodes`) der vermittelten App-Anmeldung (D4).

Beides liegt nur im Speicher (je höchstens 1000 Einträge, kurze Lebensdauer); ein Neustart
bricht laufende Anmeldungen ab, die Person versucht es erneut. Die Routen stehen in
`app/main.py` (Browser) und `app/api.py` (App). Nichts hier schreibt Code, Token oder
Einmalcode ins Protokoll.
"""

from __future__ import annotations

import base64
import hmac
import json
import secrets
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from authlib.oauth2.rfc7636 import create_s256_code_challenge
from itsdangerous import BadSignature, TimestampSigner
from starlette.requests import Request
from starlette.responses import RedirectResponse

STATE_COOKIE = "lector_oidc"
STATE_COOKIE_PATH = "/login"
STATE_COOKIE_MAX_AGE = 600  # 10 Minuten
_STATE_SALT = "lector-oidc-state"

PENDING_TTL = 600  # begonnene App-Anmeldung: 10 Minuten
CODE_TTL = 120  # Einmalcode: 2 Minuten
MAX_ENTRIES = 1000

# Feste Rückkehradresse der App (D4); die App übergibt keine, ein abweichender Wert wird
# abgelehnt.
APP_REDIRECT = "me.krinke.lector://anmeldung"


# Drosselung des Beginns einer App-Anmeldung: je Client-IP höchstens so viele Starts je Fenster.
START_MAX = 10
START_WINDOW = 600  # 10 Minuten
START_MAX_KEYS = 10000

# Gründe der Fehler-Rückkehr an die App (`me.krinke.lector://anmeldung?error=<grund>`).
APP_ERRORS = ("platform_unavailable", "denied", "throttled", "failed")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unbekannt"


def app_error_redirect(reason: str) -> RedirectResponse:
    """Fehler einer App-Anmeldung: 302 auf die feste Rückkehradresse mit `error=<grund>`, damit
    das Anmeldefenster der App sich schließt (kein JSON/HTML im Fenster)."""
    if reason not in APP_ERRORS:
        raise ValueError(f"unbekannter Grund: {reason}")
    return RedirectResponse(
        f"{APP_REDIRECT}?error={reason}", status_code=302, headers={"Cache-Control": "no-store"}
    )


# ---- State-Cookie des Browsers (D3) ------------------------------------------------------


def sign_state_cookie(secret: str, *, state: str, nonce: str, verifier: str, next_url: str) -> str:
    """Wert des Cookies `lector_oidc`: Zufallswerte der begonnenen Anmeldung samt
    Rücksprungziel, signiert (eigenes Salt, nicht mit Sitzung oder Zugangsschlüssel tauschbar)."""
    payload = json.dumps(
        {"state": state, "nonce": nonce, "verifier": verifier, "next": next_url}
    ).encode("utf-8")
    return TimestampSigner(secret, salt=_STATE_SALT).sign(base64.b64encode(payload)).decode()


def read_state_cookie(secret: str, raw: str | None) -> dict[str, str] | None:
    """Prüft Signatur und Alter (höchstens 10 Minuten); `None` bei jedem Mangel."""
    if not raw:
        return None
    try:
        data = TimestampSigner(secret, salt=_STATE_SALT).unsign(
            raw.encode("utf-8"), max_age=STATE_COOKIE_MAX_AGE
        )
        value = json.loads(base64.b64decode(data))
    except (BadSignature, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    fields = ("state", "nonce", "verifier", "next")
    if not all(isinstance(value.get(f), str) for f in fields):
        return None
    return {f: value[f] for f in fields}


def same_secret(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


# ---- Speicher mit Lebensdauer ------------------------------------------------------------


class TtlStore[T]:
    """Schlüssel → Wert mit fester Lebensdauer und Obergrenze (ältester Eintrag weicht)."""

    def __init__(
        self,
        ttl: float,
        max_entries: int = MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl
        self._max = max_entries
        self._clock = clock
        self._items: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._items)

    def purge(self) -> list[T]:
        """Entfernt abgelaufene Einträge und liefert deren Werte."""
        now = self._clock()
        expired = [key for key, (deadline, _) in self._items.items() if deadline <= now]
        return [self._items.pop(key)[1] for key in expired]

    def put(self, key: str, value: T) -> list[T]:
        """Legt einen Eintrag an; liefert die dabei verworfenen Werte (abgelaufene oder
        wegen der Obergrenze verdrängte)."""
        dropped = self.purge()
        self._items[key] = (self._clock() + self._ttl, value)
        while len(self._items) > self._max:
            dropped.append(self._items.popitem(last=False)[1][1])
        return dropped

    def try_put(self, key: str, value: T) -> tuple[bool, list[T]]:
        """Wie `put`, verdrängt aber nie: Ist der Speicher nach dem Räumen abgelaufener
        Einträge voll, wird nichts abgelegt. Liefert `(abgelegt, abgelaufene Werte)`."""
        expired = self.purge()
        if len(self._items) >= self._max:
            return False, expired
        self._items[key] = (self._clock() + self._ttl, value)
        return True, expired

    def pop(self, key: str) -> T | None:
        """Entnimmt einen Eintrag (einmalige Verwendung); abgelaufene gelten als fehlend."""
        item = self._items.pop(key, None)
        if item is None or item[0] <= self._clock():
            return None
        return item[1]

    def __contains__(self, key: object) -> bool:
        item = self._items.get(key) if isinstance(key, str) else None
        return item is not None and item[0] > self._clock()


# ---- Vermittelte App-Anmeldung (D4) --------------------------------------------------------


@dataclass(frozen=True)
class PendingLogin:
    """Eine begonnene App-Anmeldung: Zufallswerte für den Token-Tausch und die
    PKCE-`challenge` der App."""

    nonce: str
    verifier: str
    challenge: str


@dataclass(frozen=True)
class LoginCode:
    """Einmalcode: gebunden an die angelegte Sitzung und die `challenge` der App."""

    sid: str
    challenge: str


class PendingLogins:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._store: TtlStore[PendingLogin] = TtlStore(PENDING_TTL, clock=clock)

    def add(self, state: str, entry: PendingLogin) -> bool:
        """Legt die begonnene Anmeldung ab. `False`, wenn der Speicher voll ist: Es wird
        nichts verdrängt (sonst ließen sich laufende Anmeldungen gezielt abbrechen)."""
        return self._store.try_put(state, entry)[0]

    def take(self, state: str) -> PendingLogin | None:
        return self._store.pop(state)

    def __len__(self) -> int:
        return len(self._store)


class LoginCodes:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._store: TtlStore[LoginCode] = TtlStore(CODE_TTL, clock=clock)

    def issue(self, sid: str, challenge: str) -> tuple[str | None, list[LoginCode]]:
        """Stellt einen Einmalcode (256 bit) aus. Liefert `(code, verworfene)`: Zu den
        abgelaufenen Einträgen gehören Sitzungen, die der Aufrufer löschen sollte. Ist der
        Speicher voll, verdrängt er nichts und liefert `code=None` (der Aufrufer weist die
        Anmeldung ab und löscht die eigene Sitzung)."""
        code = secrets.token_urlsafe(32)
        stored, expired = self._store.try_put(code, LoginCode(sid, challenge))
        return (code if stored else None), expired

    def purge(self) -> list[LoginCode]:
        return self._store.purge()

    def redeem(self, code: str, verifier: str) -> tuple[str | None, str | None]:
        """Löst einen Code ein. Liefert `(sid, zu_löschende_sid)`: Bei Erfolg die `sid`;
        bei falschem Nachweis ist der Code verbraucht (kein zweiter Versuch) und seine Sitzung
        zu löschen. Unbekannt, abgelaufen oder bereits eingelöst: `(None, None)`."""
        entry = self._store.pop(code)
        if entry is None:
            return None, None
        if same_secret(create_s256_code_challenge(verifier), entry.challenge):
            return entry.sid, None
        return None, entry.sid

    def __len__(self) -> int:
        return len(self._store)


class StartThrottle:
    """Gleitfenster je Client-IP für den Beginn von App-Anmeldungen (`/api/v1/login/start`):
    höchstens `max_starts` je `window` Sekunden. Nur im Speicher, die Schlüsselzahl ist
    begrenzt (ältester Schlüssel weicht)."""

    def __init__(
        self,
        max_starts: int = START_MAX,
        window: float = START_WINDOW,
        max_keys: int = START_MAX_KEYS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max = max_starts
        self._window = window
        self._max_keys = max_keys
        self._clock = clock
        self._by_ip: OrderedDict[str, deque[float]] = OrderedDict()

    def allow(self, ip: str) -> bool:
        """Zählt einen Start und liefert `False`, wenn die IP ihr Kontingent verbraucht hat
        (abgewiesene Starts zählen nicht mit)."""
        now = self._clock()
        stamps = self._by_ip.get(ip)
        if stamps is not None:
            while stamps and stamps[0] <= now - self._window:
                stamps.popleft()
            if len(stamps) >= self._max:
                return False
        else:
            stamps = self._by_ip[ip] = deque()
        stamps.append(now)
        self._by_ip.move_to_end(ip)
        while len(self._by_ip) > self._max_keys:
            self._by_ip.popitem(last=False)
        return True


def new_flow_state(clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Zustand je App (für `app.state`): begonnene App-Anmeldungen, Einmalcodes und die
    bereits abgeschlossenen `state`-Werte der Browser-Anmeldung (einmalige Verwendung)."""
    return {
        "pending_logins": PendingLogins(clock),
        "login_codes": LoginCodes(clock),
        "used_states": TtlStore[None](STATE_COOKIE_MAX_AGE, clock=clock),
        "start_throttle": StartThrottle(clock=clock),
    }
