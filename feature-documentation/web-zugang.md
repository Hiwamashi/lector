# Web-Zugang — Anmeldung und Zugangsschutz

**Module:** `app/auth.py` (Herkunftsprüfung, Sitzungs-Middleware, Zugangsprüfung, Bearer-Token),
`app/main.py` (Routen `/login`, `/logout`, `/auth/status`, App-Konfiguration, Security-Header),
`app/config.py` (`auth_mode`, `lector_secret_key`, `session_cookie_secure`, `load_session_secret`,
`warn_auth_proxy_config`), `app/api.py` (App-Schnittstelle mit Bearer-Token-Weiche),
`app/templates/login.html`, `app/templates/base.html`, `app/static/app.js`

## Zweck

Der Dienst kennt zwei Zugangsmodi:

- **`AUTH_MODE=none`** (Standard): Weboberfläche vollständig offen, wie bisheriger LAN-Betrieb. Alle Routen sind ohne Anmeldung erreichbar. Die Pfade der Anmeldung (`/login`, `/login/callback`, `/api/v1/login/*`) gibt es nicht (404).
- **`AUTH_MODE=oidc`**: Weboberfläche und App erfordern Anmeldung über die KIT-Plattform (OpenID Connect). Lector nimmt keine Passwörter an. Ablauf, Endpunkte und Fehlerbilder: [plattform-anmeldung.md](plattform-anmeldung.md).

Der frühere Modus `paperless` (Anmeldung mit Paperless-Konto) ist mit dem Change `paperless-anmeldung-entfernen` entfallen. Ein noch gesetztes `AUTH_MODE=paperless` bricht den Start mit einer Meldung ab, die `AUTH_MODE=oidc` samt den OIDC-Angaben als Abhilfe nennt (siehe [konfiguration.md](konfiguration.md)). Ein Rückweg besteht nur über das frühere Image oder die Rücknahme des Changes.

Im Anmeldemodus (`oidc`) gilt die Sitzungsschicht: eigene, signierte Sitzung (Cookie `lector_session`, Zeile in `web_sessions`), Herkunftsprüfung, Zugangsschlüssel der App, Security-Header. Jede Sitzung trägt ihre Herkunft (`web_sessions.auth_source`, derzeit nur `oidc`; die Spalte bleibt für künftige Anmeldewege). Beim Start löscht Lector alle Sitzungen, deren Herkunft nicht zum aktiven Modus passt (bei `none` alle), also auch übrig gebliebene Sitzungen der Herkunft `paperless`: Ihr Cookie und ihr Zugangsschlüssel liefern danach 401.

Für die Zugangsprüfung offen sind `/healthz`, `/static/`, `/api/info` und die Pfade der Plattform-Anmeldung: `GET /login`, `/login/callback`, `/api/v1/login/start`, `/api/v1/login/exchange`. Ausnahme des Agenten-Zugangs: der Endpunkt `/mcp` (exakt, ohne Anhang) und die OAuth-Erkennungspfade `/.well-known/oauth-protected-resource` und `/.well-known/oauth-authorization-server` (samt Anhang). Der Endpunkt `/mcp` prüft statt der Sitzung das Agenten-Token; die Erkennungspfade antworten mit 404. Ohne Sitzung wird dabei weder umgeleitet noch eine Herkunft geprüft. Siehe [agenten-zugang/lector-mcp.md](agenten-zugang/lector-mcp.md). `POST /login` und `POST /api/v1/login` gibt es nicht mehr: `POST /login` antwortet 405 (der Pfad gilt nur für GET), `POST /api/v1/login` ohne Sitzung mit 401 (kein offener Pfad mehr), mit Sitzung mit 404.

## Anmeldungsablauf

1. **Anfrage ohne Sitzung** auf einer geschützten Seite (z. B. `/`) → Umleitung auf `/login?next=<pfad>` (HTTP 303).
2. **`GET /login`** leitet zur Plattform weiter (State-Cookie `lector_oidc`); ist sie nicht erreichbar, zeigt `login.html` einen Hinweis mit Link zum Neuversuch. Die Seite hat kein Formular.
3. **`GET /login/callback`**: Rückkehr von der Plattform, Austausch des Codes, neue Sitzung (neue `sid`, eine mitgebrachte wird nie übernommen und serverseitig gelöscht).
4. **`POST /logout`**: löscht die Sitzung, danach 200-Seite mit Weiterleitung zur Abmeldeseite der Plattform, sonst die Seite „Abgemeldet“.

Fehlgeschlagene, abgelehnte oder gebremste Anmeldungen protokolliert Lector mit Zeitpunkt und Absenderadresse, nie mit Code, Schlüssel oder Geheimnis (Einzelheiten in [plattform-anmeldung.md](plattform-anmeldung.md)).

## Sitzung (Session)

**Server-seitig** (Tabelle `web_sessions`): Das signierte Cookie trägt nur die Sitzungs-ID (`sid`), die tatsächliche Sitzung lebt in der Datenbank.

- **Merkmal:** Signiertes Cookie namens `lector_session`, Inhalt `{"sid": "<token>"}` (base64-JSON). Der Nutzername und Zeitstempel liegen serverseitig in der Tabelle `web_sessions`.
- **Gültigkeitsprüfung:** Eine Anfrage mit Cookie ist gültig, wenn:
  1. Die Signatur passt und höchstens 30 Tage alt ist (Cookie-Signierung, unabhängig von DB-Zustand).
  2. Die `sid` in der Tabelle `web_sessions` existiert.
  3. `last_seen_at` höchstens 30 Tage zurückliegt (**gleitende Laufzeit:** jede Nutzung erneuert sie).
  4. `created_at` höchstens 90 Tage zurückliegt (**absolute Grenze:** auch bei Nutzung längstens 90 Tage gültig).
  
  Fehlt einer dieser Punkte, ist die Sitzung ungültig.

- **Lebensdauer:** 
  - **Gleitend:** 30 Tage seit letzter Nutzung (Cookie wird bei jeder angemeldeten Antwort mit frischem Zeitstempel neu signiert).
  - **Absolut:** 90 Tage seit der Anmeldung (Höchstdauer, auch bei Nutzung).
  
- **Signierung:** `itsdangerous.TimestampSigner(secret)`, `secret` ist entweder:
  - **ENV `LECTOR_SECRET_KEY`** (wenn gesetzt) — über die Umgebung konfiguriert.
  - **Datei `<DB_PATH-Verzeichnis>/session.key`** (wenn ENV leer) — von Lector beim ersten Start erzeugt (Rechte `0600`), beim Neustart wiederverwendet (überdauert Container-Neustarts, da `/data` ein Volume ist).

- **Cookie-Attribute:**
  - `HttpOnly`: Nicht von JavaScript lesbar.
  - `SameSite=Strict`: Nicht an Anfragen von fremden Seiten mitgesendet (auch nicht an same-site Schwester-Subdomains — weitere Sicherung unter „Herkunftsprüfung").
  - `Path=/`: Für alle Routen gültig.
  - `Secure`: Nur wenn `SESSION_COOKIE_SECURE=true` (Betrieb über HTTPS hinter Proxy).

- **Abmelden einer Sitzung:** `POST /logout` löscht die Zeile mit dieser `sid` aus `web_sessions`. Andere Sitzungen derselben Person (von anderen Geräten) bleiben gültig und funktionieren weiter.

- **Kopierte Cookies:** Ein mit `Set-Cookie` übernommenes und an einem anderen Gerät genutztes Cookie trägt dieselbe `sid` — ist diese Sitzung nach dem Abmelden gelöscht, funktioniert die Kopie nicht mehr.

- **Neue `sid` bei jeder Anmeldung:** Eine vom Client mitgebrachte `sid` wird **nie** übernommen (Schutz vor Session Fixation). Bei erfolgreichem Login wird immer eine neue `sid` vergeben.

**Abmelden aller Sitzungen:** Schlüssel wechseln (ENV `LECTOR_SECRET_KEY` umschreiben oder Datei `session.key` löschen und Dienst neu starten) oder alle Zeilen aus der Tabelle `web_sessions` löschen. Alle ausstehenden Cookies werden beim nächsten Aufruf abgelehnt.

## Drosselung und Client-IP

Lector selbst prüft keine Passwörter und drosselt deshalb keine Fehlversuche. Passwörter und deren Bremse verwaltet die Plattform. Gebremst wird nur der Beginn der App-Anmeldung (`/api/v1/login/start`, `StartThrottle` in `app/oidc_flow.py`, Einzelheiten in [plattform-anmeldung.md](plattform-anmeldung.md)).

- **Abhängigkeit von uvicorn-Config:** Die Client-IP (`request.client.host`) ist nur korrekt, wenn uvicorn dem Proxy vertraut (`FORWARDED_ALLOW_IPS`). Ist die Variable falsch oder nicht gesetzt, sieht Lector für alle Anfragen dieselbe (Proxy-)IP: Die Drosselung des App-Anmeldestarts bremst dann alle gemeinsam, und die Protokollzeilen nennen die falsche Adresse. Darum wird beim Start gewarnt, wenn `AUTH_MODE=oidc` gesetzt ist und `FORWARDED_ALLOW_IPS` fehlt oder `*` ist (siehe `warn_auth_proxy_config()` in `app/config.py`). Mit `FORWARDED_ALLOW_IPS=*` muss der Proxy die `X-Forwarded-For` **ersetzen** (nicht anhängen), sonst kann ein Angreifer im LAN die Quell-IP fälschen.

## Herkunftsprüfung (CSRF-Schutz)

Alle zustandsändernden Anfragen (POST, PUT, DELETE) werden geprüft, ob ihre `Origin`- oder `Referer`-Header auf die eigene Seite zeigen. Diese Prüfung erfolgt **nur im Anmeldemodus (`AUTH_MODE=oidc`)**; im Modus `none` gibt es nichts zu erschleichen.

**Ausnahmen:**

- **Anfragen mit `Authorization: Bearer`-Token:** Diese sind von der Herkunftsprüfung ausgenommen (siehe [App-Schnittstelle](app-schnittstelle.md)). Das ist sicher, weil ein Browser keinen selbst gesetzten `Authorization`-Header an eine fremde Herkunft senden darf (CORS-Preflight erforderlich, das der Dienst verweigert).
- **`POST /api/v1/login/exchange`:** Die Einlösung des Einmalcodes der vermittelten App-Anmeldung ist ebenfalls ausgenommen (ein Browser sendet sie nie selbst), verlangt dafür aber `Content-Type: application/json` (Schutz vor untergeschobenen Anmeldungen, da ein HTML-Formular diesen Typ nicht ohne Preflight senden kann).

**Warum nötig trotz `SameSite=Strict`:** Das Cookie wird zwar nicht an andere Sites mitgesendet — aber bei same-site Subdomains (`lector.nerd-wg.eu` und `paperless.nerd-wg.eu`) genügt `SameSite=Strict` nicht. Eine XSS-Lücke oder ein hochgeladener HTML-Inhalt auf einer Schwester-Subdomain könnte sonst von dort aus eine Aktion in Lector auslösen. Daher wird zusätzlich die Herkunft geprüft.

**Logik (Funktion `origin_allowed()` in `app/auth.py`):**

- `GET`/`HEAD`/`OPTIONS`: Immer erlaubt (sicher und nötig für CORS-Preflight).
- Übrige Methoden:
  - `Authorization: Bearer`-Header vorhanden: Herkunftsprüfung übersprungen (siehe oben).
  - `Origin` vorhanden: Muss exakt `{scheme}://{host}` der eigenen Seite entsprechen.
  - `Origin` fehlt, `Referer` vorhanden: Dessen Schema und Netzwerk (`scheme://host`) müssen passen.
  - Beide Header fehlen: `403` (ungültig, verdächtig oder Nicht-Browser) — **Ausnahme:** `POST /api/v1/login/exchange` mit `Content-Type: application/json` wird akzeptiert.
  - Beide Header sind present but disagree (selten): `Origin` gewinnt.

**Im Browser:** Alle modernen Browser senden `Origin` bei `POST` von Formularen. Ein fehlender Header deutet auf einen Nicht-Browser (Script/Tool) hin, braucht ohnehin eine Sitzung.

## Zugangsschlüssel für die iOS-App (Bearer-Token)

Zusätzlich zum Cookie `lector_session` existiert ein zweiter Sitzungsnachweis: der Zugangsschlüssel (`Bearer`-Token) für die App-Schnittstelle. Beide nutzen dieselbe `sid` aus der Tabelle `web_sessions`, aber mit unterschiedlichen Signaturen:

- **Cookie:** signiert mit `TimestampSigner(secret)` ohne Salt, mit `max_age=30 Tage`.
- **Token:** signiert mit `TimestampSigner(secret, salt="lector-app-token")` ohne Altersprüfung.

Dadurch sind Cookies und Tokens nicht austauschbar — ein abgegriffenes Cookie taugt nicht als `Authorization`-Header und umgekehrt.

Über Gültigkeit entscheidet in beiden Fällen allein die Zeile in `web_sessions` (30 Tage Leerlauf, 90 Tage absolut). Der Token wird nach der Anmeldung nie erneuert.

Siehe [App-Schnittstelle](app-schnittstelle.md) für Details zur Verwendung, Gültigkeit und Abmeldung.

## Security-Header

**Middleware `SecurityHeadersMiddleware`** (`app/auth.py`) setzt folgende Header auf jede Antwort:

```
Content-Security-Policy: default-src 'self'; img-src 'self' data:; style-src 'self'; 
  style-src-attr 'unsafe-inline'; frame-ancestors 'none'; base-uri 'self'; 
  form-action 'self'
X-Frame-Options: DENY
Referrer-Policy: same-origin
X-Content-Type-Options: nosniff
```

- **CSP `style-src-attr 'unsafe-inline'`:** Ermöglicht `style=`-Attribute in HTML (z. B. für Fortschrittsbalken), verbietet aber `<style>`-Blöcke und Skripte.
- **`Referrer-Policy: same-origin`:** Der Browser sendet Referer nur bei Anfragen auf die eigene Site (nicht an fremde Ziele). Damit bleibt die URL in der Herkunftsprüfung (D5) vollständig.

**Ausnahme für die Rechnungsvorschau:** `GET /invoices/{id}/preview` liefert eine PDF-Datei und setzt eigene Header:

```
Content-Security-Policy: default-src 'self'; frame-ancestors 'self'
X-Frame-Options: SAMEORIGIN
Content-Type: application/pdf
```

- Die Route prüft den `Accept`-Header und lehnt Anfragen ab, die nicht `application/pdf` akzeptieren (HTTP 415 Unsupported Media Type). Damit lässt sich die URL nicht als HTML oder Script einbetten.
- Die CSP ist enger als auf anderen Routen: `frame-ancestors 'self'` erlaubt die Einbettung per `<object>` nur von der gleichen URL aus.
- Die Middleware überschreibt diese Header nicht, wenn die Antwort sie bereits mitbringt.

**Entfernte `/docs`-Routen:** Unabhängig vom Modus (`AUTH_MODE=none` oder `oidc`) liefert der Dienst keine automatisch erzeugten FastAPI-Dokumentationen unter `/docs`, `/redoc` oder `/openapi.json` aus.

## Verhalten bei abgelaufener Sitzung

- **Seitenanfrage auf HTML** (z. B. `GET /documents/123`): HTTP 303 Umleitung zu `/login?next=/documents/123`.
- **Fragment-Abfrage** (z. B. `GET /fragment/history?status=done`): HTTP 401 mit leerem Body.
- **SSE-Anfrage** (`GET /events`): HTTP 401 mit leerem Body — Die Verbindung wird direkt unterbrochen (kein `event`-Strom).
- **Status-Check** (`GET /auth/status`): Angemeldet = `204 No Content`, abgemeldet = `401`.
- **Anfrage ohne `text/html` im `Accept`-Header** (z. B. Abruf über `curl` oder Tool): HTTP 401.

**Im Frontend** (`app/static/app.js`):

- `fetch`-Aufrufe prüfen auf `401`; bei Erhalt erfolgt `window.location.assign("/login?next=…")`.
- `EventSource` (`/events`) meldet keinen Status-Code; bei `onerror` fragt das Skript höchstens alle 5 Sekunden `GET /auth/status` ab. Antwortet dieser mit `401`, erfolgt die gleiche Umleitung.

**Offene SSE-Ströme nach Abmelden:** Ein Strom bleibt offen, wenn eine Sitzung abgemeldet wird (z. B. auf einem anderen Gerät). Der Browser schließt die Seite nach dem Logout normalerweise ohnehin; ein von einer gestohlenen Kopie offen gehaltener Strom endet spätestens beim nächsten Reconnect, wenn `EventSource` ein fehlgeschlagenes `onerror` erhält (Verbindung unterbrochen, da die Sitzung fehlt).

## Proxy-Einrichtung (öffentlicher Betrieb)

Der Dienst läuft im Container auf Port `8001`. Zur öffentlichen Erreichung über `lector.nerd-wg.eu` wird ein TLS-terminierender Reverse Proxy davor geschaltet (z. B. nginx, Caddy, Traefik).

### DNS & Host-Header

- **DNS-Eintrag:** `lector.nerd-wg.eu` → Proxy-IP.
- **Proxy-Ziel:** `http://lector:8001` (container-interner DNS-Name im Docker-Netz).
- **Host-Header durchreichen:** Der Proxy MUSS den `Host`-Header unverändert als `lector.nerd-wg.eu` weitergeben. Lector nutzt ihn für die Herkunftsprüfung (D5).

### TLS & X-Forwarded-Header

- **TLS endet am Proxy,** nicht im Container (Zertifikat dort, privater Schlüssel dort).
- **Proxy setzt Header:**
  - `X-Forwarded-Proto: https` — Lector erfährt, dass die äußere Verbindung HTTPS ist.
  - `X-Forwarded-For: <echte-client-ip>` — Lector erfährt die Quell-IP des Clients.

- **uvicorn vertraut diesen Headern:** Nur wenn `FORWARDED_ALLOW_IPS` auf die Proxy-IP (oder deren Subnetz) gesetzt ist. Sonst ignoriert uvicorn sie, und:
  - `request.url.scheme` bleibt `http` statt `https` (Cookie `Secure` wird nicht gesendet, wenn `SESSION_COOKIE_SECURE=true`; Anmeldung funktioniert stumm nicht).
  - `request.client.host` bleibt die Proxy-IP (Drosselung sperrt alle Nutzer gemeinsam).

- **`X-Forwarded-For` richtig setzen:** Der Proxy darf den Header **ersetzen** (nicht anhängen). Anhängen ließe nur multiple Proxy-Layer zu (z. B. CDN + eigener Proxy), führt aber hier dazu, dass ein Angreifer im LAN mehrere IP-Adressen anhängen kann und die Drosselung umgeht. Mit `nginx` z. B.:
  ```
  proxy_set_header X-Forwarded-For $remote_addr;
  ```
  (nicht `$proxy_add_x_forwarded_for`, das würde den Header anhängen).

**Beispiel FORWARDED_ALLOW_IPS:**

- **Proxy im gleichen Docker-Netz** (z. B. `nginx` auf `172.17.0.2`): `FORWARDED_ALLOW_IPS=172.17.0.2` oder Subnetz `FORWARDED_ALLOW_IPS=172.17.0.0/16`.
- **Proxy auf eigenem Host** (nicht in Compose, aber erreichbar): `FORWARDED_ALLOW_IPS=<Proxy-Hostadresse>`.
- **Ohne Proxy / nur LAN:** Nicht setzen (leer lassen).
- **Wildcard `FORWARDED_ALLOW_IPS=*`:** Bequem, aber **nur akzeptabel, wenn Port `8001` nicht am Host veröffentlicht ist** (keine direkte Erreichung von außen). Mit `*` vertraut uvicorn jedem, der sich verbindet — steht Port 8001 offen, kann jeder Anfragen fälschen und die Drosselung umgehen. Der Proxy **muss** dann `X-Forwarded-For` ersetzen (siehe oben).

### SSE-Pufferung

Der SSE-Stream `/events` soll ungepuffert fließen (Live-Updates ohne Verzögerung). Manche Proxies (z. B. nginx) puffern Text-Streams standardmäßig. Das muss explizit deaktiviert werden:

**nginx-Beispiel:**
```
location / {
  proxy_pass http://lector:8001;
  proxy_buffering off;       # SSE ungepuffert
  proxy_http_version 1.1;
  proxy_set_header Connection "upgrade";
  # ... weitere Headers (Host, X-Forwarded-*, etc.)
}
```

## Bekannte Grenzen

### Kein Notfallzugang

Ist die Plattform bei einer Anmeldung nicht erreichbar, kann sich niemand neu anmelden. Bestehende Sitzungen bleiben gültig (30 Tage gleitend, höchstens 90 Tage). Das ist bewusst so entschieden: Ein zweiter Anmeldeweg hätte Angriffsfläche und Pflegeaufwand. Notfalls hilft `AUTH_MODE=none` im LAN oder die Rücknahme des Changes über das frühere Image.

### Gesperrtes Plattform-Konto

Ein Konto, das bei der Plattform deaktiviert oder gelöscht wird, bleibt bis zu 30 Tage angemeldet (wenn seine Sitzung noch gültig ist). Um alle Sitzungen sofort zu beenden, wechselt der Betreiber das Sitzungsgeheimnis (`LECTOR_SECRET_KEY` oder Löschen von `session.key`) oder löscht die Zeilen aus `web_sessions`.

## Code-Orte

| Datei | Rolle |
|---|---|
| `app/auth.py` | `origin_allowed()` (Herkunftsprüfung), `AuthMiddleware` (Sitzung + Zugangsschutz + Bearer-Token-Weiche), `_load_session()` (Prüfung gegen `web_sessions`), `sign_app_token()` (Schlüssel erzeugen), `load_app_session()` (Schlüssel prüfen), `bearer_token()` (Header parsen), `SecurityHeadersMiddleware` (Header), `SESSION_COOKIE`, `SESSION_MAX_AGE`, `SECURITY_HEADERS`, Hilfsfunktionen. |
| `app/config.py` | `Settings.auth_mode`, `.lector_secret_key`, `.session_cookie_secure`, `load_session_secret()`, `warn_auth_proxy_config()` (Warnung bei fehlendem/leerem/`*` `FORWARDED_ALLOW_IPS`). |
| `app/main.py` | Routen `GET /login`, `GET /login/callback`, `POST /logout`, `GET /auth/status`. Middleware-Einhängung, App-Flags `docs_url=None`. Lifespan: `purge_web_sessions()` beim Start. |
| `app/db.py` | Tabelle `web_sessions` (Schema). |
| `app/repository.py` | `create_web_session()`, `get_web_session()`, `touch_web_session()`, `delete_web_session()`, `purge_web_sessions()` (Repository-Schicht). |
| `app/retention.py` | `purge_web_sessions()` — Aufräum-Wrapper. |
| `app/worker.py` | Stündliche `_retention_loop()` für `purge_web_sessions()`. |
| `app/templates/login.html` | Anmeldeseite (nur Hinweis und Link zum Neuversuch, kein Formular; HTTP-Warnung). |
| `app/templates/base.html` | Anmeldestatus + Abmelde-Button (im Anmeldemodus mit Sitzung). |
| `app/oidc.py`, `app/oidc_flow.py`, `app/templates/login_weiter.html`, `app/templates/abgemeldet.html` | Plattform-Anmeldung, siehe [plattform-anmeldung.md](plattform-anmeldung.md). |
| `app/static/app.js` | Umleitung zu `/login` bei `401`, Status-Check bei SSE-Fehler. |
| `app/mcp/auth.py`, `app/mcp/server.py` | Token-Prüfung und Rate-Limit am Endpunkt `/mcp`, Ausnahme für `/mcp` und die Erkennungspfade in `app/auth.py` (siehe [agenten-zugang/lector-mcp.md](agenten-zugang/lector-mcp.md)) |

## Abhängigkeiten

- `itsdangerous` (Signierung des Session-Cookies, part of requirements in `pyproject.toml`).
