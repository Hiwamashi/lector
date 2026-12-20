# Proposal

## Why

Lector lässt seine Anmeldung bisher von Paperless prüfen (`AUTH_MODE=paperless`). Die übrigen
Werkzeuge melden sich inzwischen einheitlich über die Plattform-Anmeldung der KIT-Plattform an
(Authentik unter `https://login.krinke-it.cloud`). Lector soll sich anschließen: eine Anmeldung
für alle Werkzeuge, eine Stelle, an der Zugänge vergeben und entzogen werden, und
Zwei-Faktor-Anmeldung nach den Regeln der Plattform statt nach denen von Paperless. Die
Plattform-Seite ist vorbereitet (kit-platform, Change 7, PR #45/#46). Diese Anbindung ist die
ausdrückliche Entscheidung des Anwenders für einen weiteren externen Dienst, wie `CLAUDE.md`
sie verlangt.

## What Changes

- Neuer Zugangsmodus `AUTH_MODE=oidc`: Lector meldet Personen selbst per OpenID Connect
  (Authorization Code mit PKCE) bei der Plattform an und eröffnet danach wie bisher eine eigene
  Sitzung. Die Plattform entscheidet, wer Zugang hat (Zuordnung der Anwendung „lector“ zur Gruppe
  `admin`). Lector prüft weiterhin keine Rollen selbst.
- Die Weboberfläche leitet zur Anmeldung an die Plattform weiter. Die Rückkehr läuft über eine
  feste Adresse des Dienstes (`LECTOR_PUBLIC_URL`). Nach dem Abmelden geht es zur
  Abmeldeseite der Plattform weiter.
- Die iOS-App meldet sich im Modus `oidc` in einem Anmeldefenster des Systems an. Lector
  vermittelt die Anmeldung, gibt der App einen einmaligen Code und tauscht ihn gegen den
  bekannten Zugangsschlüssel. Schlüssel, Teilen-Erweiterung, `/api/*` und `/events` bleiben
  unverändert.
- Die Selbstauskunft `/api/info` nennt den neuen Modus. Die passwortbasierte
  App-Anmeldung `/api/v1/login` gibt es im Modus `oidc` nicht.
- Sitzungen merken sich, über welchen Weg sie entstanden sind. Beim Wechsel des Modus verfallen
  die Sitzungen des anderen Wegs.
- **Übergang:** `AUTH_MODE=paperless` bleibt als Rückfall wählbar, bis die Abnahme auf dem NAS
  und auf dem Gerät durch ist. Das Entfernen der Paperless-Anmeldung folgt als eigener Change.
  Für Paperless-Daten nutzt Lector wie bisher nur das Dienst-Token `PAPERLESS_TOKEN`.
- **BREAKING (App):** Bisherige App-Builds kennen den Modus `oidc` nicht. Vor der Umstellung
  auf dem NAS muss ein neuer TestFlight-Build installiert sein.
- Kein Forward-Auth-Outpost vor Lector. Der Caddy-Block bleibt ein schlichtes
  `reverse_proxy` (Begründung in `design.md`).

## Capabilities

### New Capabilities

- `plattform-anmeldung`: Anmeldung von Browser und App über den OpenID-Connect-Anbieter der
  Plattform. Umfasst Weiterleitung und Rückkehr, Prüfung der Anmeldebestätigung, Verhalten bei
  Abbruch und Ausfall der Plattform, die vermittelte App-Anmeldung mit Einmalcode und das
  Abmelden über die Plattform.

### Modified Capabilities

- `web-zugang`: dritter Zugangsmodus `oidc` samt Startprüfung. Die Regeln für die geschützte
  Oberfläche, die offenen Pfade, das Abmelden und die Herkunftsprüfung gelten in jedem
  Anmeldemodus statt nur im Modus `paperless`. Sitzungen sind an ihren Anmeldeweg gebunden.
- `app-schnittstelle`: Die Selbstauskunft nennt auch `oidc`. Die Antwort 401 gilt in jedem
  Anmeldemodus.
- `ios-app`: Anmeldung im Modus `oidc` über das Anmeldefenster des Systems. Ein unbekannter
  Zugangsmodus führt zum Hinweis, die App zu aktualisieren.

## Impact

- **Code:** `app/auth.py` (offene Pfade, Sitzungsherkunft), `app/main.py` (`/login`,
  `/login/callback`, `/logout`), `app/api.py` (`/api/info`, `/api/v1/login/start`,
  `/api/v1/login/exchange`), `app/config.py` (Modus, neue Variablen, Startprüfung), `app/db.py`
  (Spalte `auth_source` in `web_sessions`), neues Modul für den OIDC-Client, Templates.
- **iOS:** `ios/Shared/Network/` (`AuthModus`, `AuthSession`, `APIClient`), Anmeldeansicht,
  URL-Schema `me.krinke.lector` in `ios/project.yml`, neuer TestFlight-Build.
- **Abhängigkeit:** `authlib` (OIDC-Client, Prüfung der ID-Tokens). Es entsteht
  ausgehender Verkehr vom NAS zu `login.krinke-it.cloud`.
- **Konfiguration:** `AUTH_MODE=oidc`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`
  (aus Keeper `platform/lector-oidc`, nie ins Repo), `LECTOR_PUBLIC_URL`.
- **Plattform (kit-platform):** Eintrag „lector“ in `external-apps.yaml` von `forward-auth` auf
  `oidc` umstellen, Redirect-URI `https://lector.nerd-wg.eu/login/callback`. Der Outpost
  `kit-ext-lector` wird nicht gebraucht.
- **Betrieb:** Komodo-Stack `paperless-ngx-stack` (neue Variablen), Caddy unverändert. Die Doku
  steht in `feature-documentation/`, der Stand in `prd/PROGRESS.md`, die Hinweise in
  `CLAUDE.md` (Modi, externe Dienste).
