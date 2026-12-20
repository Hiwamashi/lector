# Plattform-Anmeldung (`AUTH_MODE=oidc`)

**Module:** `app/oidc.py` (OIDC-Client: Discovery, JWKS, Token-Tausch, ID-Token-Prüfung),
`app/oidc_flow.py` (State-Cookie, Speicher für begonnene App-Anmeldungen und Einmalcodes),
`app/main.py` (Routen `GET /login`, `GET /login/callback`, `POST /logout`, Lifespan),
`app/api.py` (`GET /api/v1/login/start`, `POST /api/v1/login/exchange`),
`app/auth.py` (offene Pfade, Sitzungsschicht), `app/config.py` (`OIDC_*`, `LECTOR_PUBLIC_URL`),
`app/templates/login.html`, `login_weiter.html`, `abgemeldet.html`.
Change: `openspec/changes/plattform-anmeldung/` (Entscheidungen D1 bis D11); der Rückfall `AUTH_MODE=paperless` entfiel mit `paperless-anmeldung-entfernen`.

## Zweck

Im Modus `AUTH_MODE=oidc` melden sich Browser und iOS-App über die KIT-Plattform (Authentik unter
`https://login.krinke-it.cloud`) an. Lector ist vertraulicher OIDC-Client (Authorization Code mit
PKCE S256) und eröffnet danach seine **eigene** Sitzung (`web_sessions`, Cookie `lector_session`
bzw. Zugangsschlüssel der App). Die Plattform-Schlüssel (Zugangs-, Erneuerungs-, ID-Token) werden
weder gespeichert noch protokolliert; vom ID-Token wertet Lector nur `preferred_username` und `sub`
aus. Den Zugang entscheidet allein die Plattform (Bindung der Anwendung „lector“ an die Gruppe
`admin`); Lector prüft keine Gruppen. Weitere Modi: [web-zugang.md](web-zugang.md).

## Konfiguration

| Variable | Pflicht bei `oidc` | Inhalt |
|---|---|---|
| `AUTH_MODE` | – | `oidc` |
| `OIDC_ISSUER` | ja | `https://login.krinke-it.cloud/application/o/lector/` (https) |
| `OIDC_CLIENT_ID` | ja | aus dem Keeper-Record `platform/lector-oidc` |
| `OIDC_CLIENT_SECRET` | ja | aus `platform/lector-oidc`, nur in der Stack-Umgebung, nie im Repo |
| `LECTOR_PUBLIC_URL` | ja | `https://lector.nerd-wg.eu` (https) |

`SESSION_COOKIE_SECURE=true` und `FORWARDED_ALLOW_IPS` sind hinter einem TLS-Proxy nötig.
Die Redirect-URI ist `LECTOR_PUBLIC_URL + /login/callback` und muss bei der Plattform exakt so
registriert sein. Vollständige Liste: [konfiguration.md](konfiguration.md). Der Start hängt nicht
an der Plattform: Discovery und JWKS werden beim ersten Bedarf geladen (1 h im Speicher, JWKS wird
bei unbekanntem `kid` einmal neu geladen); `/healthz` prüft die Plattform nicht.

## Anmeldung im Browser

1. `GET /login` (auch von der Zugangsprüfung nach `/login?next=…` umgeleitet):
   - angemeldet → 303 auf `/`, ohne die Plattform zu befragen;
   - Host der Anfrage ≠ Host von `LECTOR_PUBLIC_URL` (z. B. `http://10.51.25.51:8001`) → 302 auf
     `LECTOR_PUBLIC_URL/login?next=…` (das State-Cookie soll am richtigen Host hängen);
   - sonst: neue `state`, `nonce` und PKCE-`code_verifier`, abgelegt mit `next` im signierten Cookie
     `lector_oidc`, dann 302 zum `authorization_endpoint` (`scope=openid profile email`);
   - Plattform nicht erreichbar → Seite mit eigenem Grund („nicht erreichbar“) und Link zum
     Neuversuch (503).
2. `GET /login/callback?code&state` (oder `error`):
   - Das Cookie muss vorhanden, signiert, höchstens 10 Minuten alt sein und zum `state` passen; ein
     `state` wird nur einmal angenommen (Speicher `used_states`). Sonst Seite „abgelaufen“ (400),
     keine Sitzung.
   - `error`-Parameter → Seite „abgelehnt oder abgebrochen“ (200), keine Sitzung.
   - Token-Tausch serverseitig mit Client-Secret und Verifier, ID-Token-Prüfung (Signatur per JWKS
     nur RS256/ES256, `iss`, `aud`, `exp`/`iat`, `nonce`). Ungültig → 401, Plattform nicht erreichbar → 503.
   - Erfolg: neue Sitzung (`username = preferred_username`, `auth_source=oidc`, immer neue `sid`),
     State-Cookie gelöscht, Antwort **200 mit Meta-Refresh** auf das geprüfte Rücksprungziel.
3. Das Rücksprungziel läuft durch `safe_next()`: nur Pfade des eigenen Dienstes, sonst `/`.

### Warum 200 mit Meta-Refresh und `SameSite=Lax` für das State-Cookie

Das Sitzungs-Cookie ist `SameSite=Strict`. Die Rückkehr von der Plattform ist eine Navigation, die bei
`login.krinke-it.cloud` beginnt, also cross-site. Ein 302 vom Callback auf `next` gehört zur selben
Kette, die Browser schicken das frisch gesetzte Strict-Cookie dort nicht mit: Folge wäre eine
Anmeldeschleife. Deshalb antwortet der Callback mit einer kleinen Seite (`<meta http-equiv="refresh"
content="0;url=next">` plus sichtbarem Link). Die Navigation ab dieser Seite ist same-site. Das passt zur
CSP (kein Inline-Skript). Aus demselben Grund muss das State-Cookie `Lax` sein: Es muss bei der
cross-site-Rückkehr mitgehen. Es ist kurzlebig (10 min), enthält nur Zufallswerte und ist auf
`Path=/login` beschränkt.

## Abmelden

`POST /logout` löscht die Sitzung (nur die eigene Zeile) und antwortet mit **200 und einer kleinen
Seite**: `<meta http-equiv="refresh" content="0;url=…">` plus sichtbarem Link auf den
`end_session_endpoint` der Discovery (ohne `id_token_hint`, Vorlage `abgemeldet.html`). Authentik
zeigt dort die Abmeldung von „lector“ und bietet die globale Abmeldung an. Ist die Plattform nicht
erreichbar oder nennt die Discovery keinen Endpunkt, zeigt dieselbe Seite „Abgemeldet“ ohne
Weiterleitung, mit Link zur erneuten Anmeldung. Bewusst nicht nach `/login`: Die bestehende
Plattform-Sitzung würde die Person sofort wieder anmelden.

Warum kein 303: Chromium wendet `form-action 'self'` der `Content-Security-Policy` auch auf
Weiterleitungen nach dem Absenden des Abmelde-Formulars an und würde ein 303 zur Plattform blockieren.
Der Meta-Refresh ist eine neue Navigation und von `form-action` nicht betroffen; die Richtlinie
bleibt dadurch auf jeder Antwort unverändert.

## Vermittelte Anmeldung der App

Die App wird **kein** eigener OIDC-Client und erhält nie Plattform-Schlüssel (D2, D4). Sie startet die
Anmeldung in einer `ASWebAuthenticationSession`, Lector vermittelt. Endpunkte und Fehlercodes:
[app-schnittstelle.md](app-schnittstelle.md).

```
App                          Lector                               Plattform
 | PKCE v, c = S256(v)         |                                      |
 |--ASWebAuthSession---------->| GET /api/v1/login/start?challenge=c  |
 |                             |  pending[state] = {nonce, pkce, c}   |
 |                             |--302 authorize --------------------->|
 |                             |<-- 302 /login/callback?code&state ---|
 |                             |  state in pending -> Tausch, Prüfung |
 |                             |  Sitzung anlegen, Einmalcode an sid + c
 |<-302 me.krinke.lector://anmeldung?code=otc                          |
 |--POST /api/v1/login/exchange {code: otc, verifier: v}-->|           |
 |<-- {token, username}                                     |           |
```

- `pending` (begonnene Anmeldungen, 10 min) und Einmalcodes (256 bit, 2 min, einmalig) liegen nur im
  Speicher, je höchstens 1000 Einträge, ohne Verdrängung (`app/oidc_flow.py`). Ein Neustart bricht
  laufende Anmeldungen ab.
- Ist `state` in `pending`, ist es eine App-Anmeldung und braucht **kein** Cookie. Sie funktioniert damit
  auch, wenn die App mit der LAN-Adresse eingerichtet ist: Start und Einlösung gehen an die LAN-Adresse,
  der Callback an die öffentliche Adresse, es ist derselbe Prozess.
- Schutz gegen abgefangene Codes: Die Einlösung vergleicht `S256(verifier)` zeitkonstant mit der
  `challenge`. Nach einem falschen Nachweis ist der Code verbraucht.
- Die Rückkehradresse ist fest (`me.krinke.lector://anmeldung`); ein abweichender
  `redirect_uri`/`redirect` beim Start wird mit 400 abgelehnt.
- **Fehler-Rückkehr:** Jeder Fehler einer App-Anmeldung (Beginn über `/api/v1/login/start` oder Rückkehr
  an `/login/callback` mit einem `state` aus `pending`) antwortet mit 302 auf
  `me.krinke.lector://anmeldung?error=<grund>`, damit sich das Anmeldefenster schließt (kein JSON oder
  HTML im Fenster). Gründe: `platform_unavailable` (Plattform nicht erreichbar, Serverfehler),
  `denied` (Plattform lehnt ab oder Person bricht dort ab, `error` im Callback), `throttled`
  (Drosselung, `pending` voll), `failed` (alles andere: Token-Prüfung, kein Code, Einmalcodes voll).
  Nur eine ungültige `challenge` (und eine fremde Rückkehradresse) beim Start bleibt 400 mit JSON: ein
  Programmierfehler der App. Ein unbekannter oder abgelaufener `state` gilt als Browser-Anmeldung
  (Hinweisseite „abgelaufen“).
- **Drosselung:** `/api/v1/login/start` je Client-IP höchstens 10 Starts in 10 Minuten
  (`StartThrottle`, nur im Speicher), darüber `error=throttled`. Ist `pending` voll (1000), werden
  neue Starts mit `throttled` abgewiesen; ist der Speicher der Einmalcodes voll, scheitert die
  Anmeldung mit `failed` (und die frische Sitzung wird gelöscht). Es wird nie ein älterer Eintrag
  verdrängt, sonst ließen sich laufende Anmeldungen gezielt abbrechen.
- Die Sitzung entsteht schon im Callback. Verfällt der Code ungenutzt oder wird er falsch eingelöst, löscht
  Lector die Sitzung wieder.

## Protokoll (D10)

Protokolliert werden Beginn, Erfolg (Nutzername) und Fehlschlag (Grund) mit Absender-IP, **ohne** Code,
Token, Einmalcode, `state`, Verifier oder Client-Secret. Zugriffszeilen von uvicorn für
`/login/callback` werden auf den Pfad gekürzt (Filter `_RedactCallbackQuery` in `app/main.py`), weil
sonst `code` und `state` in der Zugriffszeile stünden.

## Fehlerbilder

| Symptom | Ursache | Hinweis im Protokoll |
|---|---|---|
| Seite „nicht erreichbar“ beim Anmelden | Plattform oder Netz (NAS erreicht `login.krinke-it.cloud` nicht), Discovery unlesbar | `Plattform-Anmeldung nicht möglich … grund=…` |
| dasselbe, Grund „issuer passt nicht zur Konfiguration“ | Discovery meldet einen anderen `issuer` als `OIDC_ISSUER` (Tippfehler, fehlender Schrägstrich am Ende ist unschädlich) | `grund=issuer passt nicht zur Konfiguration (erwartet …, Discovery nennt …)` |
| „abgelehnt oder abgebrochen“ | Person hat abgebrochen oder gehört nicht zur Gruppe `admin` | `Plattform-Anmeldung abgelehnt … fehler=…` |
| „abgelaufen“ | Anmeldung länger als 10 min offen, Cookie fehlt (Cookies blockiert, anderer Browser, Aufruf über die LAN-Adresse) oder Rückkehr wiederholt | `abgewiesen … grund=keine begonnene Anmeldung` |
| „nicht bestätigt“ | ID-Token ungültig (Signatur, `aud`, `nonce`, HS256), Code von der Plattform abgelehnt | `Plattform-Anmeldung fehlgeschlagen … grund=…` |
| Anmeldeschleife | Rückkehr als 302 statt 200 oder `SameSite` des State-Cookies nicht `Lax` (siehe oben) | – |

## Bekannte Grenzen

- Wer in der Plattform aus `admin` entfernt wird, bleibt bis zu 90 Tage in Lector angemeldet (kein Single
  Logout). Sofort wirksam ist ein Wechsel von `LECTOR_SECRET_KEY` (beendet alle Sitzungen).
- Alte App-Builds kennen `auth_mode: oidc` nicht: Der neue Build muss vor der Umstellung installiert sein.
- `email_verified` wird nicht geprüft (D7); Zugang entscheidet die Plattform (D9).
