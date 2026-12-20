# Proposal

## Why

Seit dem 2026-12-20 meldet sich Lector produktiv über die KIT-Plattform an (`AUTH_MODE=oidc`,
Change `plattform-anmeldung`). Die Abnahme im Browser und auf dem iPhone ist durch, der Rückfall
`AUTH_MODE=paperless` wurde einmal durchgespielt und wird nicht mehr gebraucht. Die
Paperless-Anmeldung ist damit ein zweiter Anmeldeweg, den niemand nutzt, der aber Code, Tests,
Angriffsfläche (Passwortformular, Drosselung, Passwort-Endpunkt der Schnittstelle) und Pflege
kostet.

## What Changes

- **BREAKING:** Der Zugangsmodus `paperless` entfällt. `AUTH_MODE` kennt nur noch `none` und
  `oidc`. Ein gesetztes `AUTH_MODE=paperless` bricht den Start mit einer klaren Meldung ab, statt
  still auf einen anderen Modus zu fallen.
- Das Anmeldeformular der Weboberfläche (Benutzername, Passwort, MFA-Code), `POST /login` und die
  Prüfung gegen Paperless (`/api/token/`) entfallen samt `LoginThrottle`.
- Die passwortbasierte App-Anmeldung `POST /api/v1/login` entfällt. Die App meldet sich nur noch
  über die Plattform an (`/api/v1/login/start`, `/api/v1/login/exchange`).
- Die iOS-App verliert das Anmeldeformular für `paperless`. Ein Server, der `paperless` meldet,
  gilt für die App als unbekannter Modus (Hinweis auf ein Update bzw. einen veralteten Server).
- Sitzungen mit der Herkunft `paperless` gibt es nicht mehr. Bestehende werden beim Start gelöscht
  (bisherige Regel aus D6), die Herkunft bleibt als Spalte für künftige Anmeldewege erhalten.
- Unverändert: `PAPERLESS_URL` und das Dienst-Token `PAPERLESS_TOKEN` für die
  Paperless-Integration. Sie haben mit der Anmeldung nichts zu tun.
- Plattformseite: Der verwaiste Keeper-Record `platform/authentik-outpost-ext-lector` wird
  gelöscht (Sascha), sofern noch vorhanden.

## Capabilities

### New Capabilities

Keine.

### Modified Capabilities

- `web-zugang`: Modus `paperless` und die Anforderungen „Die Anmeldung wird von Paperless
  geprüft“ und „Ist Paperless nicht erreichbar, schlägt nur die neue Anmeldung fehl“ entfallen;
  Zugangsmodus, Sitzungsherkunft, Protokollierung der Anmeldeversuche und die App-Anmeldung über
  die Schnittstelle werden auf `none`/`oidc` zurückgeschnitten.
- `app-schnittstelle`: Selbstauskunft nennt nur noch `none` oder `oidc`; `/api/v1/login` entfällt.
- `ios-app`: Anmeldung nur noch über die Plattform; kein Passwortformular.
- `plattform-anmeldung`: Verweise auf den Übergang und den Rückfall auf `paperless` entfallen.

## Impact

- Server: `app/config.py`, `app/auth.py`, `app/main.py`, `app/api.py`, `app/db.py`,
  `app/repository.py`, Vorlagen (`login.html`, Dashboard und Seitenleiste, `app.js`), Tests der
  Paperless-Anmeldung.
- iOS: `DTOs.swift` (`AuthModus`), `AuthSession`, `AnmeldeAnsicht`, Einrichtungs- und
  Sitzungsmodell, UI-Test-Startkonfiguration und Tests; neuer TestFlight-Build.
- Doku: `feature-documentation/web-zugang.md`, `plattform-anmeldung.md`, `app-schnittstelle.md`,
  `konfiguration.md`, `ios-app/einrichtung-und-anmeldung.md`, `.env.example`, `CLAUDE.md`,
  `prd/PROGRESS.md`.
- Betrieb: In Komodo entfällt der Rückfall-Kommentar zu `AUTH_MODE: paperless`. Kein Rückweg mehr
  ohne Rücknahme des Changes.
