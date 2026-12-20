# Design

## Context

Motivation siehe `proposal.md` (Why). Stand, der den Ansatz prägt:

- **Heutige Anmeldung:** Lector leiht sich nur die Prüfung von Paperless (`/api/token/`) und
  führt danach eigene Sitzungen in SQLite (`web_sessions`, 30 Tage gleitend, höchstens 90 Tage).
  Nachweis per Cookie `lector_session` (HttpOnly, `SameSite=Strict`) oder per Bearer-Schlüssel
  der App (dieselbe `sid`, anderer Salt). Die reine ASGI-`AuthMiddleware` schützt alles außer
  den offenen Pfaden und prüft die Herkunft zustandsändernder Anfragen. Diese Schicht bleibt
  erhalten. Ausgetauscht wird nur, wer die Person bestätigt.
- **Proxy:** `lector.nerd-wg.eu` und alle anderen `*.nerd-wg.eu` zeigen per CNAME auf
  `elfgenweg.krinke.me` (Heimanschluss). Dort antwortet **Caddy** (`server: Caddy`, HTTP/3) und
  reicht an das NAS `10.51.25.51` weiter, Lector auf Port `8001`. Die Caddy-Blöcke sind
  minimal (`reverse_proxy` ohne eigene `header_up`, vgl. `nas-stacks/komodo/README.md`).
  Die Caddy-Konfiguration liegt in keinem Repo.
- **502 am 2026-12-20, 13:04:** Nicht Lector-spezifisch. `lector`, `paperless`, `komodo`,
  `ntfy` und `paperless-mcp` unter `nerd-wg.eu` antworten alle mit 502 von Caddy. Caddy erreicht
  also das NAS bzw. dessen Docker nicht. Das muss vor jeder Abnahme behoben sein (Task 1.1).
- **Plattform:** Authentik unter `https://login.krinke-it.cloud`. Die Anwendung „lector“ ist an
  die Gruppe `admin` gebunden. Die Discovery unter
  `/application/o/lector/.well-known/openid-configuration` antwortet bereits, mit Issuer
  `https://login.krinke-it.cloud/application/o/lector/` und `end_session_endpoint`.
- **App:** `AuthModus` in `ios/Shared/Network/DTOs.swift` ist ein striktes Enum
  (`none`, `paperless`). Ein unbekannter Wert lässt die Decodierung von `/api/info` scheitern,
  die App meldet dann „Kein Lector gefunden“. Bundle-ID `me.krinke.lector`, bisher kein
  URL-Schema.

## Goals / Non-Goals

**Goals:**

- Browser und App melden sich über die Plattform an, mit einer Sitzungsschicht für beide.
- Rückfall auf `AUTH_MODE=paperless` durch bloßes Umstellen der Variable, bis zur Abnahme.
- Keine zusätzlichen Container und keine Sonderkonfiguration am Proxy.

**Non-Goals:**

- Entfernen der Paperless-Anmeldung. Das folgt als eigener Change nach der Abnahme.
- Paperless-Zugriffe im Namen der angemeldeten Person. Es bleibt bei `PAPERLESS_TOKEN`.
- Eigene Rollen- oder Gruppenprüfung in Lector.
- Single Logout, also das Beenden von Lector-Sitzungen, wenn die Plattform-Sitzung endet.
- Anmeldung der Agenten bzw. des MCP-Dienstes (`agenten-zugang`) über die Plattform.

## Decisions

### D1: Variante B – Lector spricht selbst OIDC, kein Forward-Auth

Lector wird OIDC-Client (Authorization Code + PKCE) und eröffnet danach seine bestehende eigene
Sitzung. Variante A (Forward-Auth über den Outpost `kit-ext-lector`, Lector vertraut
`X-authentik-*`-Headern) verworfen:

| Kriterium | A: Forward-Auth + Header | B: OIDC in Lector |
|---|---|---|
| iOS-App, `/api/*`, `/events` | URLSession hat kein Authentik-Cookie. `/api/*` müsste am Outpost ausgenommen werden (`skip_path_regex`), Lector bräuchte trotzdem einen eigenen Token-Weg. Zwei Schutzschichten mit Lücken dazwischen | ein Weg: vermittelte Anmeldung, danach der bekannte Bearer-Schlüssel |
| Vertrauensgrenze | Header-Vertrauen hängt an korrekter Caddy-Konfiguration *und* daran, dass niemand Port 8001 im LAN direkt erreicht. `FORWARDED_ALLOW_IPS` regelt nur `X-Forwarded-*` in uvicorn, nicht fremde Header | Lector prüft eine signierte Bestätigung selbst, der Proxy ist sicherheitlich unbeteiligt |
| Betrieb | zusätzlicher Outpost-Container im Heimnetz, Token aus Keeper, Caddy `forward_auth` plus Route `/outpost.goauthentik.io/*` | Caddy unverändert, ein Client-Geheimnis mehr in der Stack-Umgebung |
| Sitzungsdauer | Authentik-Token 12 h, danach Neuanmeldung, auch mitten im SSE-Strom | Lector-Sitzung wie bisher 30/90 Tage, die Plattform nur beim Anmelden |
| Ausfall der Plattform | Outpost oder Authentik weg, dann ist Lector komplett weg | nur neue Anmeldungen scheitern (wie heute bei Paperless) |
| Spec-Bestand | Sitzung, Abmelden, Herkunftsprüfung müssten neu gedacht werden | bleiben, nur der Bestätiger wechselt |
| Aufwand in Lector | gering für den Browser, hoch für die App | mittel (OIDC-Client, App-Flow) |

Ausschlaggebend sind die App und die Vertrauensgrenze: Mit A entstünde für die App ohnehin ein
eigener Token-Weg in Lector, und der Proxy würde zur Sicherheitskomponente.

### D2: Lector ist vertraulicher Client, die App erhält nie Plattform-Schlüssel

Bei Authentik gibt es genau einen Client `lector`, vertraulich (Client-Secret), mit genau einer
Redirect-URI `https://lector.nerd-wg.eu/login/callback`. Die App wird **kein** eigener
öffentlicher Client. Lector vermittelt ihre Anmeldung (D4).

- *Warum:* Eine einzige, feste Redirect-URI. Kein Custom-Scheme bei Authentik. Die App bleibt
  beim bewährten Lector-Schlüssel (Teilen-Erweiterung, `/events`, 30/90-Tage-Regel). Dass
  Plattform-Schlüssel nie Lector verlassen, ist so am einfachsten zu halten.
- *Alternative:* Die App als öffentlicher Client mit eigenem Redirect
  (`me.krinke.lector:/oauth`), Lector prüft Authentik-Access-Tokens pro Anfrage. Verworfen:
  zweiter Client, Token-Lebensdauer 12 h mit Refresh-Logik in App und Erweiterung, und jede
  API-Anfrage hinge an der Erreichbarkeit der JWKS.

### D3: Browser-Flow und die SameSite-Falle

1. `GET /login` (Modus `oidc`): Ist die Person angemeldet, geht es zu `/`. Weicht der Host von
   `LECTOR_PUBLIC_URL` ab, folgt ein 302 auf `LECTOR_PUBLIC_URL/login?next=…`. Sonst erzeugt
   Lector `state`, `nonce` und PKCE-`code_verifier`, legt sie mit `next` in ein signiertes
   Cookie `lector_oidc` (HttpOnly, **`SameSite=Lax`**, `Secure` nach
   `SESSION_COOKIE_SECURE`, Path `/login`, 10 min) und antwortet mit 302 auf den
   `authorization_endpoint` (`scope=openid profile email`, `code_challenge_method=S256`).
2. `GET /login/callback`: Ein `error`-Parameter führt zur Seite „abgelehnt oder abgebrochen“.
   Sonst prüft Lector `state` gegen das Cookie, tauscht den Code serverseitig mit Secret und
   Verifier und prüft das ID-Token (Signatur per JWKS, `iss`, `aud`, `exp`/`iat`, `nonce`).
   Danach legt es die Sitzung an (`username = preferred_username`, `auth_source = oidc`) und
   löscht das State-Cookie.
3. **Falle:** Das Sitzungs-Cookie ist `SameSite=Strict`. Die Rückkehr ist eine Navigation, die bei
   `login.krinke-it.cloud` beginnt, also cross-site. Ein 302 vom Callback auf `next` gehört zur
   selben Kette, und Browser schicken das frische Strict-Cookie dort nicht mit. Folge wäre eine
   Anmeldeschleife. Deshalb antwortet der Callback mit **200 und einer kleinen Seite**
   (`<meta http-equiv="refresh" content="0;url=next">` plus sichtbarem Link). Deren Navigation
   startet same-site. Das passt zur CSP (kein Inline-Skript). Aus demselben Grund muss das
   State-Cookie `Lax` sein. Es ist kurzlebig, enthält nur Zufallswerte und ist auf `/login`
   beschränkt, die Regel „Sitzungsmerkmal nicht cross-site“ betrifft es also nicht.
4. `/login/callback` kommt zu den offenen Pfaden. `POST /login` gibt es im Modus `oidc` nicht
   (404).

### D4: Vermittelte App-Anmeldung mit Einmalcode

```
App                         Lector                              Authentik
 | PKCE v, c=S256(v)          |                                     |
 |--ASWebAuthSession--------->| GET /api/v1/login/start?challenge=c |
 |                            |  pending[state]={nonce,pkce,c} (RAM, 10 min)
 |                            |--302 authorize -------------------->|
 |                            |<-- 302 /login/callback?code&state --|
 |                            |  state in pending? -> Token-Tausch, ID-Token prüfen
 |                            |  Sitzung anlegen, otc (256 bit, 2 min, einmalig) an sid+c
 |<-302 me.krinke.lector://anmeldung?code=otc                       |
 |--POST /api/v1/login/exchange {code: otc, verifier: v}-->|        |
 |<-- {token, username}  (wie bisher LoginOut)             |        |
```

- Ist `state` in `pending` vorhanden, handelt es sich um eine App-Anmeldung. Sonst greift die
  Cookie-Prüfung aus D3. App-Anmeldungen brauchen **kein** Cookie. Damit funktioniert die
  Anmeldung auch, wenn die App mit der LAN-Adresse eingerichtet ist: Start und Einlösung gehen an
  die LAN-Adresse, der Callback an die öffentliche, es ist derselbe Prozess.
- Login-CSRF und abgefangene Codes verhindert die PKCE-Bindung App↔Lector (`challenge` beim
  Start, `verifier` beim Einlösen). Ein fremdes Programm mit demselben URL-Schema kann den
  Code ohne Verifier nicht einlösen.
- Die Rückkehradresse ist fest im Server hinterlegt (`me.krinke.lector://anmeldung`). Die App
  übergibt keine, ein abweichender Parameter wird abgelehnt.
- Die Sitzung entsteht schon im Callback. Verfällt der Code ungenutzt, bleibt eine Sitzung ohne
  Schlüssel zurück, die nach 30 Tagen von selbst abläuft. Alternativ beim Verfall löschen; das
  entscheidet die Umsetzung, die Spec ist davon nicht betroffen.
- `pending` und die Einmalcodes liegen nur im Speicher, je höchstens 1000 Einträge. Ein Neustart
  bricht laufende Anmeldungen ab, die Person versucht es erneut. Ist ein Speicher voll, wird
  **nichts verdrängt**: neue Starts werden abgewiesen (sonst ließen sich laufende Anmeldungen gezielt
  abbrechen).
- **Fehler-Rückkehr:** Scheitert eine App-Anmeldung (beim Start oder bei der Rückkehr mit einem
  `state` aus `pending`), antwortet Lector mit 302 auf `me.krinke.lector://anmeldung?error=<grund>`,
  `grund` ∈ `platform_unavailable` (Plattform nicht erreichbar, Serverfehler), `denied` (Plattform
  lehnt ab oder Person bricht ab), `throttled` (Drosselung, `pending` voll), `failed` (alles andere,
  auch Einmalcodes voll). So schließt sich das Anmeldefenster, und es steht weder JSON noch HTML darin.
  Eine ungültige `challenge` beim Start bleibt 400 mit JSON (Fehler der App).
- **Drosselung:** `/api/v1/login/start` je Client-IP höchstens 10 Starts in 10 Minuten, darüber
  `error=throttled`.
- App: `ASWebAuthenticationSession` mit `callbackURLScheme "me.krinke.lector"`,
  `prefersEphemeralWebBrowserSession = false`, damit eine Safari-Sitzung der Plattform
  wiederverwendet wird. URL-Schema in `ios/project.yml` eintragen.

### D5: Feste öffentliche Adresse `LECTOR_PUBLIC_URL`

Die Redirect-URI wird aus `LECTOR_PUBLIC_URL` gebildet, nicht aus dem Host der Anfrage. Authentik
prüft sie strikt, und der Host hinter dem Proxy ist nicht verlässlich. Für den Browser erzwingt
D3 Schritt 1 den Start unter dieser Adresse, weil das State-Cookie sonst am falschen Host hängt.

### D6: Sitzungen tragen ihre Herkunft

Neue Spalte `web_sessions.auth_source` (`paperless` | `oidc`), nachgezogen über
`_MIGRATIONS`. Bestehende Zeilen bekommen `paperless`. Beim Start löscht Lector alle
Sitzungen, deren Herkunft nicht zum aktiven Modus passt (bei `none` alle). So kann ein Rückfall
keine alten Sitzungen wiederbeleben, und Benutzernamen aus zwei Quellen mischen sich nicht.
*Alternative:* Herkunft bei jeder Anfrage prüfen statt einmal löschen. Gleiche Wirkung, aber mehr
Laufzeitlogik.

### D7: Bibliothek `authlib`

`authlib` bringt Discovery, PKCE, Token-Tausch über `httpx` (bereits Abhängigkeit) und die
JOSE-Prüfung inklusive JWKS-Rotation. Die Starlette-Integration wird **nicht** genutzt, weil sie
die `SessionMiddleware` voraussetzt. Benutzt werden die Bausteine `AsyncOAuth2Client` und
`authlib.jose`. Discovery und JWKS werden beim ersten Bedarf geladen und eine Stunde
zwischengespeichert. Bei unbekanntem `kid` lädt Lector die JWKS einmal neu. Eine fehlgeschlagene Discovery wird
30 s lang ohne neuen Netzaufruf erneut gemeldet (negativer Zwischenspeicher). Der Start hängt
nicht an der Plattform.
Die Plattform hat für den Client auch den Grant `refresh_token` freigeschaltet. Lector nutzt ihn
nicht: Es fordert kein `offline_access` an und bewahrt keine Plattform-Schlüssel auf (D2).
Vom ID-Token wertet Lector nur `preferred_username` aus. `email_verified` wird **nicht**
geprüft, weil die Plattform es nur dann als `true` meldet, wenn `kit_email_verified` zur
aktuellen Adresse passt. Eine Prüfung würde sonst gültige Anmeldungen abweisen.
*Alternative:* `pyjwt[crypto]` plus eigener Token-Tausch. Weniger Abhängigkeit, mehr
selbstgeschriebener Sicherheitscode. Verworfen.

### D8: Abmelden

`POST /logout` löscht die Sitzung wie bisher und antwortet dann mit **200 und einer kleinen
Seite** (`<meta http-equiv="refresh" content="0;url=…">` plus sichtbarem Link, analog D3) auf den
`end_session_endpoint` der Discovery, ohne `id_token_hint` (D2: keine Tokens aufbewahren).
Authentik zeigt dort die Abmeldung von „lector“ und bietet die globale Abmeldung an. Kein 303:
Chromium wendet `form-action 'self'` der CSP auch auf Weiterleitungen nach dem Absenden des
Abmelde-Formulars an; der Meta-Refresh ist eine neue Navigation, die CSP bleibt unverändert. Ist die
Discovery nicht abrufbar, zeigt die Seite „Abgemeldet“ ohne Weiterleitung, mit Link zur erneuten
Anmeldung. Nach `/login` wird bewusst nicht geleitet, weil die bestehende Plattform-Sitzung die
Person sonst sofort wieder anmelden würde.

### D9: Zugang entscheidet allein die Plattform

Lector wertet keine `groups`-Claims aus. Die Bindung der Anwendung an `admin` greift in
Authentik schon beim `authorize`. Das entspricht der heutigen Regel „wen Paperless akzeptiert“.
Ein optionales `OIDC_REQUIRED_GROUP` als zweite Sicherung wäre später ohne Spec-Bruch
ergänzbar.

### D10: Drosselung und Protokoll

Im Modus `oidc` nimmt Lector keine Passwörter an, die `LoginThrottle` bleibt dem Modus
`paperless` vorbehalten. Protokolliert werden Beginn, Erfolg (Nutzername) und Fehlschlag (Grund)
mit Absender-IP, ohne Code, Token, Einmalcode oder Secret.

### D11: Konfiguration

| Variable | Pflicht bei | Inhalt |
|---|---|---|
| `AUTH_MODE` | – | `none` \| `oidc` \| `paperless` |
| `OIDC_ISSUER` | `oidc` | `https://login.krinke-it.cloud/application/o/lector/` |
| `OIDC_CLIENT_ID` | `oidc` | aus Keeper `platform/lector-oidc` |
| `OIDC_CLIENT_SECRET` | `oidc` | aus Keeper `platform/lector-oidc`, nur in der Komodo-Stack-Umgebung |
| `LECTOR_PUBLIC_URL` | `oidc` | `https://lector.nerd-wg.eu` |

`SESSION_COOKIE_SECURE=true` und `FORWARDED_ALLOW_IPS` (IP des Caddy) bleiben wie bisher nötig.

## Risks / Trade-offs

- [Wer in Authentik aus `admin` entfernt wird, bleibt bis zu 90 Tage in Lector angemeldet] →
  Dokumentieren. Sofort wirksam ist ein Wechsel von `LECTOR_SECRET_KEY` (beendet alle
  Sitzungen). Single Logout ist Non-Goal.
- [Alte App-Builds scheitern an `auth_mode: oidc`] → Reihenfolge im Migrationsplan: Der neue
  TestFlight-Build kommt vor der Umstellung.
- [SameSite-Falle erzeugt eine Anmeldeschleife] → D3 (200-Seite statt 302) plus Test, der die
  Antwort des Callbacks prüft. Abnahme in Safari, Firefox und Chrome.
- [NAS erreicht `login.krinke-it.cloud` nicht (ausgehende Regeln, DNS)] → Vorab vom Container
  aus prüfen (Task 1.2).
- [Authentik signiert ohne Signaturschlüssel mit HS256 und dem Client-Secret] → Die Plattform
  setzt einen RS256-Signaturschlüssel. Lector akzeptiert nur RS256/ES256 und lehnt HS* ab.
- [Gesamtausfall hinter Caddy (aktuell 502)] → Vor der Abnahme beheben. Das ist unabhängig von
  diesem Change.

## Migration Plan

1. Server-Teil umsetzen und ausrollen, `AUTH_MODE` bleibt `paperless`. Neue Routen sind dann
   404, das Verhalten ist unverändert.
2. Plattform: Eintrag „lector“ auf `oidc` umstellen, Keeper-Record `platform/lector-oidc` füllen
   (kit-platform-Session).
3. iOS-Build mit `oidc`-Unterstützung über TestFlight verteilen und installieren. Er läuft
   weiter gegen `paperless`.
4. In Komodo die `OIDC_*`-Variablen und `LECTOR_PUBLIC_URL` setzen, `AUTH_MODE=oidc`,
   Neustart. Alle Paperless-Sitzungen verfallen (D6), Anmeldung im Browser und in der App neu.
5. Abnahme (Tasks Gruppe 6).
6. **Rückfall:** `AUTH_MODE=paperless` und Neustart. Plattform-Sitzungen verfallen, die
   Paperless-Anmeldung funktioniert wie vorher. Der App-Build beherrscht beide Modi.
7. Nach der Abnahme: Folge-Change `paperless-anmeldung-entfernen`, außerdem den Outpost
   `kit-ext-lector` und die Forward-Auth-Anwendung auf der Plattform abbauen, falls noch
   vorhanden.

## Open Questions

- Soll Authentik nach der Abmeldung zu Lector zurückleiten (`post_logout_redirect_uri`)? Das
  hängt davon ab, ob die eingesetzte Authentik-Version die Adresse registrieren lässt. Für die
  Spec genügt die Abmeldeseite der Plattform.
