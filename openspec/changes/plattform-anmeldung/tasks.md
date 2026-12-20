# Tasks

## 1. Vorbedingungen

- [x] 1.1 **(manuell, Sascha)** Ursache des 502 hinter Caddy beheben. Am 2026-12-20 antworteten alle `*.nerd-wg.eu` mit 502, also ist das NAS `10.51.25.51` bzw. sein Docker für Caddy nicht erreichbar. Prüfen: `curl -s -o /dev/null -w "%{http_code}" https://lector.nerd-wg.eu/healthz` liefert 200. — *Erledigt 2026-12-20: NAS hing nach dem Neustart vom 19.12. (Link aktiv, kein IP-Verkehr); nach Neustart durch Sascha `/healthz` 200, alle `*.nerd-wg.eu` wieder erreichbar.*
- [x] 1.2 **(manuell)** Vom Lector-Container aus die Plattform erreichen: `docker exec <lector> python -c "import httpx;print(httpx.get('https://login.krinke-it.cloud/application/o/lector/.well-known/openid-configuration').status_code)"`. Prüfen: Ausgabe 200. — *Geprüft 2026-12-20 im Container über das Komodo-Terminal: `/usr/local/bin/python` mit `urllib` liefert 200. Hinweis: `httpx` liegt nur im App-venv (`/app/.venv/bin/python`), nicht im System-Python.*
- [x] 1.3 `authlib` in `pyproject.toml` aufnehmen und installieren. Prüfen: `python -c "import authlib.jose, authlib.integrations.httpx_client"` läuft ohne Fehler.

## 2. Konfiguration und Sitzungsherkunft

- [x] 2.1 `app/config.py`: `AUTH_MODE` um `oidc` erweitern, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` und `LECTOR_PUBLIC_URL` ergänzen, Pflicht- und `https`-Prüfung in der gemeinsamen Startprüfung (D11). `PAPERLESS_URL` ist nur bei `paperless` Pflicht. Prüfen: Tests für die Szenarien „unvollständige Angabe“ (beide Beanstandungen gemeinsam) und „ohne Paperless-Adresse“ grün (`pytest -q tests/test_config.py`).
- [x] 2.2 `app/db.py`/`app/repository.py`: Spalte `web_sessions.auth_source` per `_MIGRATIONS`, Standard `paperless`. Beim Start Sitzungen anderer Herkunft löschen (D6). Prüfen: Tests „Wechsel des Anmeldemodus“ und „Rückfall“ sowie Migration einer bestehenden DB grün.
- [x] 2.3 `app/auth.py`: `auth_context`/`auth_active` für beide Anmeldemodi, offene Pfade im Modus `oidc` um `/login/callback`, `/api/v1/login/start` und `/api/v1/login/exchange` ergänzen, `/api/v1/login/exchange` von der Herkunftsprüfung ausnehmen. Prüfen: bestehende `tests/test_web_auth.py` grün, neue Tests für offene bzw. geschützte Pfade im Modus `oidc` grün.
- [x] 2.4 `.env.example` und `feature-documentation/konfiguration.md` um die neuen Variablen ergänzen (Platzhalter, Herkunft Keeper `platform/lector-oidc`, kein Wert). Prüfen: `rg -n "OIDC_CLIENT_SECRET" .env.example feature-documentation/konfiguration.md` zeigt beide Stellen ohne echten Wert.

## 3. Browser-Anmeldung über die Plattform

- [x] 3.1 Neues Modul `app/oidc.py`: Discovery und JWKS mit 1-h-Cache und Nachladen bei unbekanntem `kid`, Aufbau der Authorize-URL mit PKCE, Token-Tausch, ID-Token-Prüfung (nur RS256/ES256; `iss`, `aud`, `exp`, `nonce`), eigener Fehlertyp für „nicht erreichbar“ (D7). Prüfen: Unit-Tests mit Test-Schlüsselpaar und `httpx.MockTransport` für gültiges Token, falsche Signatur, fremden `iss`/`aud`, abgelaufenes Token, falsche `nonce`, HS256 und nicht erreichbare Discovery.
- [x] 3.2 `GET /login` im Modus `oidc`: angemeldet → `/`, fremder Host → `LECTOR_PUBLIC_URL/login`, sonst State-Cookie `lector_oidc` (`SameSite=Lax`, Path `/login`, 10 min, signiert) und 302 zur Plattform; Plattform nicht erreichbar → Seite mit eigenem Grund und Neuversuch. `POST /login` → 404 (D3). Prüfen: Web-Tests für die Szenarien „Bereits angemeldet“, „Aufruf über die Adresse im lokalen Netz“ und „Plattform beim Anmelden nicht erreichbar“.
- [x] 3.3 `GET /login/callback`: `error`-Parameter, State-Prüfung gegen das Cookie, einmalige Verwendung, Token-Tausch, Sitzung mit `preferred_username` und `auth_source=oidc`, Antwort **200 mit Meta-Refresh** auf das geprüfte Rücksprungziel (D3). Prüfen: Tests „Erfolgreiche Anmeldung“ (Antwort ist 200, setzt `lector_session` und enthält den Meta-Refresh auf `next`), „Rückkehr ohne begonnene Anmeldung“, „Wiederholte Rückkehr“, „Plattform verweigert den Zugang“, „Fremdes Rücksprungziel“.
- [x] 3.4 `POST /logout` im Modus `oidc`: Sitzung löschen, 303 auf `end_session_endpoint`, sonst Seite „Abgemeldet“ (D8). Login-Template und Kopfzeile für `oidc` anpassen (Anmeldeseite ohne Formular, Name aus der Plattform). Prüfen: Tests „Abmelden im Browser“ und „Abmelden ohne erreichbare Plattform“. In der Oberfläche erscheint „Abmelden“ auf jeder Seite.
- [x] 3.5 Protokollierung nach D10. Prüfen: Test mit `caplog` stellt sicher, dass weder Code noch Token noch Secret im Protokoll stehen, aber Nutzername und Ergebnis.
- [x] 3.6 Doku: `feature-documentation/plattform-anmeldung.md` neu (Ablauf, Endpunkte, SameSite-Begründung, Konfiguration, Fehlerbilder), `feature-documentation/web-zugang.md` auf drei Modi umstellen, `feature-documentation/README.md` verlinken. Prüfen: Die Dateien nennen `/login/callback` und `AUTH_MODE=oidc`.

## 4. Vermittelte App-Anmeldung (Server)

- [x] 4.1 `GET /api/v1/login/start?challenge=…`: nur Modus `oidc` (sonst 404), Challenge-Format prüfen, ein abweichender Rückkehrparameter wird abgelehnt, `pending[state]` im Speicher (10 min, höchstens 1000), 302 zur Plattform. Der Callback erkennt App-Anmeldungen an `state`, legt die Sitzung und einen Einmalcode an (256 bit, 2 min, einmalig) und leitet auf `me.krinke.lector://anmeldung?code=…` (D4). Prüfen: Tests „Erfolgreiche Anmeldung der App“ (bis zur Weiterleitung), „App über die Adresse im lokalen Netz“ und „Rückkehr an ein anderes Ziel“.
- [x] 4.2 `POST /api/v1/login/exchange` (JSON `{code, verifier}`): S256-Prüfung, einmalig, Ablauf, Antwort `{token, username}` wie `LoginOut`, Fehler einheitlich als `invalid_credentials` (401). Prüfen: Tests „Abgefangener Code ohne Nachweis“, „Code zweimal eingelöst“, „Abgelaufener Code“ und „Anmeldung über die App in einem anderen Modus“. Der Schlüssel funktioniert anschließend für `/api/v1/documents` und `/events`.
- [x] 4.3 `/api/info` liefert `auth_mode: "oidc"` ohne Aussteller oder Client-ID, `/api/v1/login` antwortet im Modus `oidc` mit 404 und Fehlercode. Prüfen: Tests „Selbstauskunft im Modus `oidc`“ und „Passwort-Anmeldung im Modus `oidc`“.
- [x] 4.4 Doku: `feature-documentation/app-schnittstelle.md` (neue Endpunkte, Fehlercodes, Ablaufdiagramm). Prüfen: Abschnitt zu `/api/v1/login/start` und `/exchange` vorhanden.

## 5. iOS-App

- [x] 5.1 `DTOs.swift`: `AuthModus` um `oidc` erweitern, unbekannte Werte als eigener Fall statt Decodierfehler. Die Einrichtung fordert dann zum Aktualisieren auf. Prüfen: Unit-Test „Unbekannter Zugangsmodus“ in `LectorTests`.
- [x] 5.2 URL-Schema `me.krinke.lector` in `ios/project.yml` (nur App-Target). Anmeldung per `ASWebAuthenticationSession` (PKCE-Paar erzeugen, Start-URL aus der gespeicherten Serveradresse, Callback auswerten, `/api/v1/login/exchange`, Schlüssel in die Keychain-Gruppe wie bisher). Abbruch durch die Person ohne Fehlermeldung. Prüfen: `AuthSessionTests` mit `TransportAttrappe` für Erfolg, Abbruch und abgelehnte Einlösung. `xcodegen` und der Build laufen durch.
- [x] 5.3 Anmeldeansicht: im Modus `oidc` nur „Mit KIT-Plattform anmelden“, im Modus `paperless` das bisherige Formular. Prüfen: Die UI-Test-Startkonfiguration (`UITestStart.swift`) deckt beide Modi ab.
- [x] 5.4 Doku `feature-documentation/ios-app/einrichtung-und-anmeldung.md` (Modus `oidc`, URL-Schema, Ablauf). Neuen TestFlight-Build hochladen. Prüfen: Build in TestFlight verfügbar, Nummer in `prd/PROGRESS.md` notiert. — *Build 0.1.0 (3) am 2026-12-20 hochgeladen („Upload succeeded“), in PROGRESS notiert.*

## 6. Rollout und Abnahme

- [x] 6.1 **(kit-platform)** Eintrag „lector“ in `external-apps.yaml` auf `oidc`: vertraulicher Client, Redirect-URI strikt `https://lector.nerd-wg.eu/login/callback`, Scopes `openid profile email`, RS256-Signaturschlüssel, Bindung an `admin` bleibt. Keeper-Record `platform/lector-oidc` füllen. Prüfen: Die Discovery nennt `id_token_signing_alg_values_supported` mit `RS256`. — *Erledigt 2026-12-20 durch kit-platform PR #49 (Apply-Runs 50625244615, 50625433771). Discovery geprüft: nur `RS256`, PKCE `S256`, `end_session_endpoint` vorhanden, keine `post_logout_redirect_uri` registriert. Proxy-Provider und Outpost `kit-ext-lector` entfernt; der verwaiste Keeper-Record `platform/authentik-outpost-ext-lector` wird von Sascha gelöscht.*
- [ ] 6.2 **(manuell, Sascha)** In Komodo (`paperless-ngx-stack`, Dienst `lector`) `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` (aus Keeper) und `LECTOR_PUBLIC_URL` setzen, `AUTH_MODE=oidc`, `SESSION_COOKIE_SECURE=true` und `FORWARDED_ALLOW_IPS` beibehalten. Caddy bleibt unverändert (`reverse_proxy` ohne `forward_auth`). Nur nach installiertem Build aus 5.4. Prüfen: `/api/info` meldet `oidc`, `/healthz` 200.
- [ ] 6.3 **(manuell)** Abnahme im Browser (Safari, Firefox, Chrome): Anmeldung ohne Schleife mit Rücksprung auf eine Detailseite, Upload, Aktion, Live-Strom, Abmelden zur Plattform-Abmeldeseite, Zugriff eines Kontos ohne `admin` abgelehnt, Aufruf über `http://10.51.25.51:8001` leitet auf die öffentliche Adresse um. Prüfen: Ergebnisse in `prd/PROGRESS.md`.
- [ ] 6.4 **(manuell)** Abnahme auf dem Gerät: Einrichtung, Anmeldung über die Plattform, Historie live, Scan übergeben, Teilen-Menü, Abmelden und erneut anmelden. Prüfen: Ergebnisse in `feature-documentation/ios-app/abnahme.md`.
- [ ] 6.5 Rückfall einmal durchspielen: `AUTH_MODE=paperless`, Anmeldung über Paperless klappt, dann zurück auf `oidc`. Prüfen: Beide Wechsel verlangen eine neue Anmeldung (D6).
- [ ] 6.6 `prd/PROGRESS.md` (Abschnitt Plattform-Anmeldung, Stand, Abnahme) und `CLAUDE.md` (Modi in Konfiguration/Vorgaben, Plattform-Anmeldung als externer Dienst) nachziehen, `graphify update .` ausführen. Prüfen: `rg -n "AUTH_MODE" CLAUDE.md` nennt `oidc`.

## Workflow follow-up

- Nach der Abnahme Change archivieren (`/opsx:archive`).
- Folge-Change `paperless-anmeldung-entfernen` anlegen (Modus `paperless`, `LoginThrottle`, Formular in App und Web entfernen).
- kit-platform: Forward-Auth-Anwendung und Outpost `kit-ext-lector` abbauen, falls angelegt.
