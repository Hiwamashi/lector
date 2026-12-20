# Tasks

## 1. Konfiguration

- [x] 1.1 `app/config.py`: `AUTH_MODE` auf `none`/`oidc` beschränken; `paperless` mit eigener Meldung samt Abhilfe beanstanden (D1); Pflichtprüfung von `PAPERLESS_URL` für die Anmeldung entfernen. `.env.example` und `feature-documentation/konfiguration.md` anpassen. Prüfen: `tests/test_config.py` deckt „Früherer Modus `paperless`“ (Start scheitert, Meldung nennt `AUTH_MODE=oidc`), „Anmeldung über Paperless ohne Paperless-Adresse“ (beanstandet wird `AUTH_MODE`, nicht `PAPERLESS_URL`) und die gemeinsame Meldung mehrerer Beanstandungen ab.

## 2. Server: Passwort-Anmeldung entfernen

- [x] 2.1 `app/main.py`: `POST /login`, den Passwort-Ablauf (`_attempt_login`, Protokollierung der Fehlversuche) und `LoginThrottle` entfernen; `GET /login` führt nur noch die Plattform-Anmeldung. `login.html` ohne Formular. Prüfen: Tests für `GET /login` (Weiterleitung zur Plattform), `POST /login` liefert keine Anmeldung (404/405), abgelehnte Plattform-Anmeldung wird ohne Code/Schlüssel protokolliert.
- [x] 2.2 `app/api.py`: `POST /api/v1/login` und die Fehlercodes `invalid_credentials`, `mfa_required`, `paperless_unavailable` entfernen (D5). Prüfen: `POST /api/v1/login` liefert im Modus `oidc` ohne Sitzung 401, mit Sitzung und im Modus `none` 404; `/api/info` nennt nur `none` oder `oidc`.
- [x] 2.3 `app/auth.py`: `AUTH_MODES` auf `oidc`, `LoginThrottle` löschen, Ausnahmepfade für `/api/v1/login` in Zugangs- und Origin-Prüfung entfernen (D2). Prüfen: `tests/test_auth.py`/`tests/test_oidc_zugang.py` – offen bleiben genau `/healthz`, `/static`, `GET /login`, `/login/callback`, `/api/info`, `/api/v1/login/start`, `/api/v1/login/exchange`; Abmelden ohne passende Herkunft wird abgelehnt.
- [x] 2.4 `app/paperless.py`: `LoginResult`, `obtain_token` und die MFA-Heuristik löschen (D3). Prüfen: `rg -n "obtain_token|LoginResult|LoginThrottle" app tests` findet nichts; Paperless-Sync- und Dokumentansicht-Tests laufen unverändert.
- [x] 2.5 `app/repository.py`/`app/db.py`: Vorgabe der Sitzungsherkunft `oidc`, Kommentare bereinigen (D4). Prüfen: Test „Wechsel des Anmeldemodus“ – eine vorhandene `paperless`-Sitzung ist nach dem Start mit `oidc` gelöscht und ihr Zugangsschlüssel liefert 401.
- [x] 2.6 Tests der Passwort-Anmeldung entfernen oder auf `oidc` umstellen (`tests/test_paperless_login.py`, `tests/test_web_auth.py`, `tests/test_api.py`, `tests/test_auth.py`, `tests/test_oidc_login.py`). Prüfen: `uv run pytest` vollständig grün, `uv run ruff check app tests` sauber.
- [x] 2.7 Doku: `feature-documentation/web-zugang.md`, `plattform-anmeldung.md` (Übergang/Rückfall streichen), `app-schnittstelle.md`, `README.md` des Doku-Ordners. Prüfen: `rg -n "AUTH_MODE=paperless|Modus \`paperless\`" feature-documentation` findet nur noch historische Hinweise.

## 3. iOS-App

- [x] 3.1 `DTOs.swift`: `AuthModus.paperless` und `LoginAnfrage` entfernen, `paperless` landet in `.unbekannt` (D6). Prüfen: `DekodierungTests` – `"paperless"` dekodiert zu `.unbekannt("paperless")`.
- [x] 3.2 `AuthSession`/`APIClient`: Passwort-Anmeldung und die Fehlerfälle `ungueltigeAnmeldedaten`, `mfaErforderlich`, `paperlessNichtErreichbar` entfernen; Plattform-Anmeldung und `gebremst` bleiben. Prüfen: `AuthSessionTests` grün.
- [x] 3.3 `SitzungsModell`, `EinrichtungsModell`, `AnmeldeAnsicht`: kein Formular mehr, unbekannter Modus nicht mehr „wie `paperless`“ (D6); Kommentare in `TeilenModell` bereinigen. Prüfen: `SitzungsModellTests`, `EinrichtungsModellTests` grün; Einrichtung mit Modus `paperless` fordert zum Aktualisieren auf.
- [x] 3.4 `UITestStart`: Attrappe der Passwort-Anmeldung entfernen, Vorgabemodus `oidc`; `AnmeldungUITests` anpassen. Prüfen: `xcodegen generate`, LectorTests und AnmeldungUITests grün, Release-Build mit Warnungen als Fehler.
- [x] 3.5 Doku `feature-documentation/ios-app/einrichtung-und-anmeldung.md`; `CURRENT_PROJECT_VERSION` auf 4. Prüfen: Abschnitt zur Passwort-Anmeldung entfernt, Build-Nummer 4 in `ios/project.yml`.

## 4. Rollout und Abschluss

- [x] 4.1 Merge nach `main`, Image-Build abwarten; in Komodo die Rückfall-Bemerkung zu `AUTH_MODE: paperless` aus der Compose-Datei entfernen und `lector` neu ausrollen. Prüfen: `/api/info` meldet `oidc`, `/healthz` 200, `POST /api/v1/login` ohne Sitzung 401 (kein Schlüssel), Anmeldung im Browser per Plattform klappt. — *Erledigt 2026-12-20: Image aus Merge `9f458b6` ausgerollt, Rückfall-Bemerkung entfernt; `/api/info` `oidc`, `/healthz` 200, `POST /api/v1/login` 401, `POST /login` 405, Browser-Anmeldung per SSO klappt.*
- [x] 4.2 Build 0.1.0 (4) zu TestFlight hochladen und auf dem iPhone kurz prüfen (Anmeldung, Teilen). Prüfen: Build-Nummer in `prd/PROGRESS.md`. — *Erledigt 2026-12-20: Build 0.1.0 (4) von Sascha auf dem iPhone bestätigt.*
- [x] 4.3 `CLAUDE.md` (Modi `none`/`oidc`, kein Rückfall), `prd/PROGRESS.md` nachziehen, `graphify update .` ausführen. Prüfen: `rg -n "paperless" CLAUDE.md` nennt `AUTH_MODE=paperless` nicht mehr als Option.

## Workflow follow-up

- Nach der Abnahme Change archivieren (`/opsx:archive`).
