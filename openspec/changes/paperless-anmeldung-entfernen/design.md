# Design

## Context

Siehe proposal.md (Why). Stand im Code nach `plattform-anmeldung`:

- `app/config.py`: `auth_mode: Literal["none", "oidc", "paperless"]`, Pflichtprüfung von
  `PAPERLESS_URL` bei `paperless`.
- `app/auth.py`: `AUTH_MODES = ("oidc", "paperless")`, `LoginThrottle` (nur für die
  Passwort-Anmeldung genutzt; der Start der App-Anmeldung hat eine eigene Drosselung in
  `app/oidc_flow.py`).
- `app/main.py`: Passwort-Ablauf (`_attempt_login` mit `obtain_token`, `LoginThrottle`,
  Protokollierung), `POST /login`, Formular in `login.html`.
- `app/api.py`: `POST /api/v1/login` nur im Modus `paperless`, Fehlercodes
  `invalid_credentials`, `mfa_required`, `paperless_unavailable`, `throttled`.
- `app/paperless.py`: `LoginResult`, `obtain_token` und die MFA-Heuristik dienen nur der
  Anmeldung. Der Rest des Moduls (Sync, Dokumentansicht) nutzt das Dienst-Token.
- `app/repository.py`: `create_web_session(..., auth_source="paperless")` als Vorgabe,
  `delete_web_sessions_not_from` beim Start.
- iOS: `AuthModus.paperless`, Passwort-Anmeldung in `AuthSession`, Formular in
  `AnmeldeAnsicht`, `SitzungsModell` behandelt einen unbekannten Modus „wie `paperless`“,
  Attrappe in `UITestStart`, Fehlercodes in `APIClient`.
- Produktiv läuft `AUTH_MODE=oidc` (Image `git-cdfdeb7`, App-Build 0.1.0 (3)).

## Goals / Non-Goals

**Goals:**
- Genau ein Anmeldeweg (`oidc`) neben `none`; aller Code, der nur der Passwort-Anmeldung
  diente, ist entfernt, nicht nur abgeschaltet.
- Ein veraltetes `AUTH_MODE=paperless` fällt beim Start klar auf statt still umzuschalten.

**Non-Goals:**
- Keine Änderung an der Plattform-Anmeldung selbst (Abläufe, Einmalcode, Drosselung des Starts).
- Keine Änderung an der Paperless-Integration (`PAPERLESS_URL`, `PAPERLESS_TOKEN`).
- Kein Umbau der Sitzungstabelle; `auth_source` bleibt.

## Decisions

**D1 Veralteter Wert `paperless` bricht den Start mit eigener Meldung ab.**
`AUTH_MODE` wird `Literal["none", "oidc"]`. Damit die Startprüfung nicht nur „unbekannter Wert“
meldet, prüft ein Validator vorab auf `paperless` und nennt die Abhilfe (`AUTH_MODE=oidc` plus die
vier OIDC-Angaben). Die Beanstandung läuft durch die bestehende gemeinsame Fehlersammlung.
*Alternative:* `paperless` stillschweigend als `oidc` deuten. Verworfen: Ohne OIDC-Angaben
startet der Dienst dann ohnehin nicht, und ein stiller Wechsel des Anmeldewegs ist schlechter
nachvollziehbar als eine klare Meldung.

**D2 Passwort-Endpunkte verschwinden, statt 404 zu liefern.**
`POST /login` und `POST /api/v1/login` werden entfernt. Die Antwort folgt dann aus dem Routing:
`POST /login` hat keine Route mehr (405 bzw. 404 je nach Methode und Pfad), `/api/v1/login` ist kein offener
Pfad mehr: ohne Sitzung antwortet die Zugangsprüfung mit 401, mit Sitzung oder im Modus `none`
liefert das Routing 404. Der Ausnahmepfad für `/api/v1/login` in der
Zugangsprüfung und der Origin-Prüfung entfällt; offen bleiben `/login` (GET), `/login/callback`,
`/api/v1/login/start`, `/api/v1/login/exchange`, `/api/info`, `/healthz` und `/static`.
*Alternative:* Routen behalten und 404 werfen. Verworfen: toter Code, den Tests weiter pflegen müssten.

**D3 `LoginThrottle`, `obtain_token`, `LoginResult` und die MFA-Heuristik werden gelöscht.**
Sie haben keinen anderen Nutzer. Die Drosselung des App-Anmeldestarts (`StartThrottle`) bleibt.

**D4 Sitzungsherkunft bleibt, Vorgabe wird `oidc`.**
`create_web_session` verlangt die Herkunft künftig ausdrücklich bzw. setzt `oidc` als Vorgabe.
Der bestehende Start-Aufräumer löscht im Modus `oidc` alles, was nicht `oidc` ist, also auch
übrig gebliebene `paperless`-Sitzungen. Im Modus `none` bleibt das bisherige Verhalten.

**D5 Fehlercodes der Schnittstelle.**
`invalid_credentials`, `mfa_required` und `paperless_unavailable` entfallen serverseitig.
`throttled` und die Rücksprungfehler der vermittelten Anmeldung (`platform_unavailable`,
`denied`, `throttled`, `failed`) bleiben. In der App entfallen die Fälle, die nur die
Passwort-Anmeldung kannte.

**D6 iOS: `paperless` wird zum unbekannten Modus.**
`AuthModus.paperless` entfällt; der Wert landet in `.unbekannt("paperless")`. Die Einrichtung
fordert dann wie bei jedem unbekannten Modus zum Aktualisieren auf. Da ein aktueller Server
`paperless` nie meldet, betrifft das nur einen veralteten Server. `SitzungsModell` behandelt
`nil`/unbekannt nicht mehr „wie `paperless`“, sondern zeigt die Plattform-Anmeldung nur bei
`oidc` und sonst den Hinweis zur Einrichtung. Formular, Passwort-Anmeldung in `AuthSession`,
`LoginAnfrage` und die Attrappe der Passwort-Anmeldung in `UITestStart` entfallen.

**D7 Reihenfolge der Auslieferung.**
Server und App sind unabhängig auslieferbar: Der Server meldet weiter `oidc`, die App ab Build 3
kann das bereits. Der neue App-Build enthält nur Aufräumarbeit. Vor dem Server-Rollout muss in
Komodo `AUTH_MODE: oidc` stehen (ist der Fall); die Rückfall-Bemerkung in der Compose-Datei
wird entfernt.

## Risks / Trade-offs

- [Kein Rückweg mehr bei einem Ausfall der Plattform] → Bestehende Sitzungen bleiben 30 Tage
  gleitend gültig; im Notfall `AUTH_MODE=none` nur im LAN oder Rücknahme dieses Changes über
  das vorige Image (`git-cdfdeb7`).
- [Ein vergessenes `AUTH_MODE=paperless` in einer Umgebung verhindert den Start] → gewollt (D1);
  die Meldung nennt die Abhilfe.
- [Alte App-Builds (≤ 2) können sich weiterhin nicht anmelden] → seit `plattform-anmeldung`
  ohnehin so; Build 3 ist installiert.

## Migration Plan

1. Server und Tests umbauen, Image über den Merge nach `main` bauen lassen.
2. In Komodo die Rückfall-Bemerkung in der Compose-Datei entfernen, Dienst `lector` neu ausrollen.
   Prüfen: `/api/info` meldet `oidc`, `/healthz` 200, `POST /api/v1/login` 404.
3. App-Build 0.1.0 (4) zu TestFlight hochladen.
4. **Rücknahme:** Image `git-cdfdeb7` fest einstellen; dort ist `paperless` noch wählbar.
