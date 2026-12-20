# Einrichtung und Anmeldung — iOS-App

**Module:** `ios/Shared/Network/` (`APIClient`, `AuthSession`, `ServerKonfiguration`, `ServerAdresse`, `TokenStore`), `ios/Lector/UI/` (Einrichtungsansicht, Anmeldeformular, `SitzungsModell`), `app/api.py` (`/api/info`, `/api/v1/login`, `/api/v1/logout`)

## Zweck

Beim ersten Start fragt die iOS-App nach der Serveradresse und prüft die Erreichbarkeit. Im Modus `AUTH_MODE=oidc` folgt die Anmeldung über die KIT-Plattform in einem Anmeldefenster des Systems, im Modus `AUTH_MODE=paperless` eine Anmeldung gegen Paperless mit optional erforderlichem MFA-Code. Der erhaltene Zugangsschlüssel wird sicher in der Keychain abgelegt und für alle nachfolgenden API-Anfragen verwendet. Die Sitzung bleibt über die Lebensdauer des Geräts erhalten, bis die App abgemeldet wird oder der Schlüssel abläuft.

## Serveradresse und Normalisierung

### Eingabe und Validierung

Die Person gibt eine Basis-Adresse ein (z. B. `lector.nerd-wg.eu` oder `192.168.1.42`). Die App normalisieret diese:

1. **Schema ergänzen:** Fehlt das Schema, wird `https://` ergänzt.
2. **Trailing Slash entfernen:** Ein `/` am Ende wird gelöscht.
3. **Beispiele nach Normalisierung:**
   - `lector.nerd-wg.eu` → `https://lector.nerd-wg.eu`
   - `http://192.168.1.42/` → `http://192.168.1.42`

### ATS-Regeln (`NSAllowsLocalNetworking`)

Apples **App Transport Security** (`NSAllowsLocalNetworking`, nicht `NSAllowsArbitraryLoads`) erlaubt `http://` nur für lokale Adressen:

- **.local-Domänen** (Bonjour): `*.local`
- **Private IPv4-Bereiche:** `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`
- **Lokale IPv6:** `fe80::/10` (Link-Local)
- **Hostnamen ohne Punkt** (Single-Label): `meinrouter` oder `nas` (keine TLD)

Alle anderen `http://`-Adressen werden von ATS blockiert. Die App prüft dies zusätzlich selbst (in `ServerAdresse`), damit die Fehlermeldung verständlich bleibt und nicht `NSError(domain: NSURLErrorDomain, code: -1200)` angezeigt wird.

### Info-API-Prüfung

Bevor die Adresse gespeichert wird, ruft die App `GET <adresse>/api/info` auf. Die Antwort muss sein:

```json
{
  "service": "lector",
  "api_version": 1,
  "auth_mode": "none", "paperless" oder "oidc"
}
```

- **Feld `service`:** Muss exakt `"lector"` sein (sonst ist es nicht der richtige Dienst).
- **Feld `api_version`:** Muss `1` sein. Bei Abweichung zeigt die App einen Hinweis wie „Diese App unterstützt die Schnittstellen-Version nicht" (keine Fehlerkaskaden).
- **Feld `auth_mode`:** Bestimmt, ob Anmeldung erforderlich ist (`paperless` mit Formular, `oidc` über die Plattform) oder die App sofort zur Historie geht (`none`).
- **Unbekannter `auth_mode`:** Nennt der Dienst einen Modus, den die App-Version nicht kennt, ist das kein Decodierfehler. `AuthModus` führt ihn als `.unbekannt(String)`, `ServerPruefung` wirft `unbekannterZugangsmodus`, und die Einrichtung meldet „Bitte aktualisiere die App“ statt „Kein Lector gefunden“. Die Adresse wird dann nicht gespeichert; beim Start-Check bleibt der bisherige Modus erhalten und `serverHinweis` trägt dieselbe Aufforderung.

Fehlt die Antwort oder hat einen anderen Inhalt, meldet die App „Kein Lector gefunden unter dieser Adresse".

## Anmeldung über die Plattform (Modus `oidc`)

Die Anmeldeansicht zeigt im Modus `oidc` kein Formular, nur den Knopf „Mit KIT-Plattform anmelden“. Die App fragt weder Passwort noch Code ab und erhält nie einen Plattform-Schlüssel; Lector vermittelt die Anmeldung (Server: `feature-documentation/plattform-anmeldung.md`, `app-schnittstelle.md`).

### Ablauf

1. `AuthSession.anmeldenUeberPlattform` erzeugt ein PKCE-Paar (`PKCEPaar`: 32 Zufallsbytes → `verifier` mit 43 Zeichen, `challenge = base64url(SHA256(verifier))` ohne Padding, Methode S256).
2. Das Anmeldefenster (`ASWebAuthenticationSession`) öffnet `<server>/api/v1/login/start?challenge=<challenge>` mit `callbackURLScheme = me.krinke.lector` und `prefersEphemeralWebBrowserSession = false`, damit eine bestehende Safari-Sitzung der Plattform wiederverwendet wird.
3. Lector leitet zur Plattform, nach der Anmeldung zurück auf `me.krinke.lector://anmeldung?code=<einmalcode>`.
4. Die App löst den Code ein: `POST /api/v1/login/exchange` mit `{"code": …, "verifier": …}` → `200 {"token", "username"}`. Den Schlüssel legt `TokenStore` im selben Keychain-Speicher ab wie im Modus `paperless`, die Teilen-Erweiterung liest ihn von dort.

### Fehler und Abbruch

Vertrag mit dem Dienst: Jeder Fehler einer App-Anmeldung (Beginn oder Rückkehr) endet mit `302` auf `me.krinke.lector://anmeldung?error=<grund>`, `grund` ∈ `platform_unavailable`, `denied`, `throttled`, `failed`. Nur eine ungültige `challenge` beim Start bleibt `400` (JSON, Programmierfehler der App). Der Erfolg bleibt `?code=…`.

| Fall | Verhalten der App |
|---|---|
| Person schließt das Fenster (`ASWebAuthenticationSessionError.canceledLogin`) | `WebAnmeldungFehler.abgebrochen` → Ergebnis `.abgebrochen`, **keine** Meldung, zurück zur Anmeldung, es wird nichts gesendet |
| Rückkehr `me.krinke.lector://anmeldung?error=platform_unavailable` (Plattform nicht erreichbar, Serverfehler) | `plattformNichtErreichbar`: „Die KIT-Plattform ist nicht erreichbar. Bitte später erneut versuchen.“ |
| Rückkehr mit `?error=denied` (Plattform lehnt ab, Person bricht dort ab) | `plattformAbgelehnt`: „Die Anmeldung wurde von der KIT-Plattform abgelehnt oder abgebrochen.“ |
| Rückkehr mit `?error=throttled` (Drosselung, Speicher voll) | `plattformGedrosselt`: „Zu viele Anmeldeversuche. Bitte später erneut versuchen.“ |
| Rückkehr mit `?error=failed` oder einem unbekannten Grund (ungültiger `state`, Token-Prüfung, abgelaufen) | `plattformAnmeldungFehlgeschlagen` (Text wie unten); nichts wird eingelöst |
| Rückkehr ohne `code` und ohne `error` oder an ein anderes Ziel als `anmeldung` | `plattformAnmeldungFehlgeschlagen`, nichts wird eingelöst |
| Einlösen mit `401 invalid_credentials` (Code unbekannt, abgelaufen, schon verwendet, Verifier falsch) | `plattformAnmeldungFehlgeschlagen`: „Die Anmeldung über die KIT-Plattform ist fehlgeschlagen. Bitte versuche es erneut.“ |
| Einlösen mit `404` (Dienst steht nicht im Modus `oidc`) | `unerwartet(status: 404)` |
| Kein Netz beim Einlösen | `keinNetz` |

### Testbarkeit

Das Anmeldefenster steckt hinter dem Protokoll `WebAnmeldung` (`ios/Shared/Network/WebAnmeldung.swift`). `SystemWebAnmeldung` (App-Target) ist die echte Umsetzung mit `presentationContextProvider` (Fenster der aktiven Szene). Unit-Tests nutzen Attrappen neben `TransportAttrappe`; die UI-Tests nutzen im Debug `UITestWebAnmeldung` (kehrt mit dem Code `attrappen-code` zurück, mit `-UITEST_WEB_ABBRUCH` als Abbruch) und den Attrappen-Transport, der `/api/v1/login/exchange` beantwortet. Startargument: `-UITEST_AUTH_MODUS oidc`.

### URL-Schema

`me.krinke.lector` steht als `CFBundleURLTypes` in `ios/Lector/Config/Info.plist`, nur im App-Target (nicht in der Info.plist der Share Extension). `ios/project.yml` trägt dazu nur einen Kommentar: Ein `info:`-Block würde die handgepflegte Info.plist von XcodeGen überschreiben lassen. `ASWebAuthenticationSession` fängt das Schema selbst ab; die Eintragung hält es zusätzlich für den Rückkehr-Link bereit.

## Anmeldung (Modus `paperless`)

### Vier Ablehnungsgründe

Die Anmeldung über `/api/v1/login` (POST mit `Content-Type: application/json`) kann vier Fehler zurückgeben:

| HTTP-Status | `error.code` | Anzeige | Passwort erhalten |
|---|---|---|---|
| 401 | `invalid_credentials` | „Anmeldung fehlgeschlagen" | ja (behalten) |
| 401 | `mfa_required` | „MFA-Code erforderlich" | ja (behalten) |
| 503 | `paperless_unavailable` | „Paperless ist nicht erreichbar" | ja (behalten) |
| 429 | `throttled` | „Zu viele Fehlversuche. Bitte später erneut versuchen" | ja (behalten) |

Bei `invalid_credentials` und `mfa_required` zählen die Versuche gegen die serverseitige Drosselung. Bei `throttled` verbietet der Server weitere Versuche. Bei `paperless_unavailable` wird die Verbindung zu Paperless nicht versucht oder schlägt fehl (der Dienst zählt dies nicht als Fehlversuch).

### MFA-Workflow

Die App stellt drei Eingabefelder dar:

1. **Nutzername** (Textfeld)
2. **Passwort** (Passwort-Typ)
3. **MFA-Code** (optional Zahlenfeld, je nach Konfiguration)

Beim ersten Versuch werden alle drei Felder gesendet. Antwortet der Server mit `401 mfa_required`, wird **Nutzername und Passwort behalten** (nicht gelöscht), und ein Hinweis „Code erforderlich" angezeigt. Die Person kann dann nur den Code-Feld korrigieren und erneut versuchen.

Ein falscher MFA-Code ergibt `invalid_credentials` (Unterscheidung möglich, aber beide gelten als Fehlversuch).

## Zugangsschlüssel (Bearer-Token)

### Speicherung in der Keychain

Nach erfolgreicher Anmeldung erhält die App einen `token` (Zugangsschlüssel), den die Funktion `sign_app_token()` auf dem Server erzeugt hat. Dieser Token wird **ausschließlich** in der Keychain des Geräts gespeichert, nicht im Arbeitsspeicher oder in Dateien.

- **Klasse:** `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` — Der Token ist lesbar, nachdem das Gerät zum ersten Mal entsperrt wurde, und bleibt nur auf diesem Gerät verfügbar. Beim Entsperren (Face ID, PIN) wird der Zugriff erneut überprüft.
- **Zugriffsgruppe:** `$(AppIdentifierPrefix)me.krinke.lector.shared` — Beide Targets (`Lector` und `LectorShare`-Extension) können den Token lesen und schreiben. Dies ermöglicht der Share Extension, Dateien ohne erneute Anmeldung hochzuladen.
- **Schlüssel:** `lector_app_token` (oder ähnlich, siehe `TokenStore`-Implementierung).

### Kein Refresh erforderlich

Der Token wird **nach der Anmeldung nie erneuert**. Er bleibt gültig, solange die Zeile in der Server-Tabelle `web_sessions` existiert:

- **30 Tage Leerlauf:** Jede erfolgreiche API-Anfrage erneuert die `last_seen_at` auf dem Server.
- **90 Tage absolut:** Unabhängig von der Nutzung ist der Token nach 90 Tagen ungültig.

Das unterscheidet sich bewusst vom Cookie-Ablauf in der Weboberfläche, wo das Cookie bei jeder Anfrage neu signiert wird. Die iOS-App muss nicht mitbekommen, dass der Server die Sitzung „erneuert" hat.

## Sitzungszustände

Die App verwaltet drei Sitzungszustände:

1. **Nicht eingerichtet:** Keine Serveradresse vorhanden → Einrichtungsansicht zeigen.
2. **Angemeldet:** Serveradresse + gültiger Token in der Keychain → Historie zeigen.
3. **Abgemeldet/Sitzung ungültig:** Serveradresse vorhanden, aber Token fehlt oder ist ungültig (oder `401` vom Server) → Anmeldeformular zeigen, Adresse beibehalten.

Das Modell `SitzungsModell` speichert den aktuellen Zustand und triggert die entsprechende Ansicht über SwiftUI-Binding. Beim App-Start wird `api_version` geprüft (siehe „Start-Prüfung" unten).

## 401-Verhalten vs. Netzwerkfehler

### Ein 401 ist eine echte Anmeldung

Ein `401 not_authenticated` vom Server bedeutet, dass der Zugangsschlüssel ungültig ist — entweder weil er abgelaufen ist oder die Sitzung wurde auf dem Server gelöscht (z. B. weil der Nutzer sich abgemeldet hat oder das Sitzungsgeheimnis geändert wurde).

**Verhalten:**

- Der `APIClient` **löscht** den Token aus der Keychain.
- Das `SitzungsModell` wechselt auf „Angemeldet nötig" und zeigt das Anmeldeformular.
- Die Serveradresse bleibt erhalten (wechseln nicht auf „Nicht eingerichtet").

### Netzwerkfehler und 5xx löschen den Token nicht

Fehler wie Timeout, Verbindungsabbruch, DNS-Fehler oder `5xx`-Fehler (Server-Fehler) bedeuten, dass die Kommunikation fehlschlagen ist — nicht, dass der Token ungültig ist.

**Verhalten:**

- Der Token bleibt in der Keychain.
- Der `APIClient` wirft einen `NetworkError` (oder ähnlich).
- Die Ansicht zeigt „Verbindung fehlgeschlagen" und bietet „Erneut versuchen".
- Beim nächsten erfolgreichen Aufruf wird der Token weiterhin verwendet.

Dies verhindert, dass die App den Token bei kurzfristigem Netzwerkausfall oder Server-Wartungsfenster verwirft.

## Abmelden

Die Person kann sich in den Einstellungen abmelden. Dabei:

1. **Server benachrichtigen (beste Mühe):** `POST /api/v1/logout` wird aufgerufen, falls der Server erreichbar ist. Der Request trägt den aktuellen Token als `Authorization: Bearer`.
2. **Token löschen:** Der Token wird in jedem Fall aus der Keychain entfernt, unabhängig davon, ob der Server antwortet.
3. **Zustand wechseln:** Das `SitzungsModell` zeigt das Anmeldeformular, die Serveradresse bleibt.

Ist der Server nicht erreichbar (Netzwerkfehler, Offline-Modus), wird der Token trotzdem gelöscht — die App bleibt anmeldefrei und kann später neu eingerichtet werden.

## Serverwechsel

Die App bietet in den Einstellungen die Möglichkeit, eine neue Serveradresse einzurichten. Beim Wechsel:

1. **Alter Token gelöscht:** Der bisherige Token wird aus der Keychain entfernt.
2. **Neue Adresse validiert:** Die neue Adresse wird wie bei der Ersteinrichtung gegen `/api/info` geprüft.
3. **Anmeldung erforderlich:** Die App wechselt zur Anmeldeansicht für den neuen Server.

Dies verhindert, dass der alte Token versehentlich bei einer anderen Lector-Instanz verwendet wird.

## Modus `none` (keine Anmeldung)

Wenn `/api/info` die Antwort `"auth_mode": "none"` liefert:

- Die Anmeldeansicht wird **nicht gezeigt**.
- Die App fährt direkt zur Historie fort.
- Der `APIClient` sendet keinen `Authorization`-Header.
- Die Routen `/api/v1/login` und `/api/v1/logout` sind nicht vorhanden (würden `404` antworten).

Im Modus `none` ist die ganze Lector-Instanz offen (wie die Weboberfläche ohne `AUTH_MODE=paperless`). Die App schränkt nicht ein, wer Zugang hat.

## Start-Prüfung von `api_version`

Jedes Mal, wenn die App startet und bereits eine Serveradresse vorhanden ist, wird `GET /api/info` erneut aufgerufen, um die Version zu prüfen. Dies geschieht, bevor die Historie oder andere Daten geladen werden.

**Zweck:**

- **Server-Update erkannt:** Wurde der Server auf ein neueres Image mit einer anderen `api_version` aktualisiert, erkennt die App das und zeigt einen klaren Hinweis (z. B. „Diese App-Version unterstützt die neue Schnittstelle nicht").
- **Rollback erkannt:** Wurde der Server auf ein älteres Image zurückgesetzt, erkennt die App das ebenfalls.
- **Downtime:** Bei einem Server-Downgrade von `api_version: 1` auf `404` oder fehlender Antwort zeigt die App „Kein Lector gefunden", nicht Fehlerkaskaden.

Sollte die Versionsabfrage fehlschlagen (Netzwerkfehler, Timeout), wird das offline akzeptiert und die App fährt mit den zuletzt bekannten Einstellungen fort.

## Code-Orte

| Datei | Rolle |
|---|---|
| `ios/Shared/Network/APIClient.swift` | HTTP-Client, `async`/`await`, Header setzen, 401-Behandlung, Fehlerklassifikation |
| `ios/Shared/Network/AuthSession.swift` | Sitzungsverwaltung, Anmeldestatus (eingerichtet/angemeldet/abgemeldet), Token-Validierung |
| `ios/Shared/Network/ServerKonfiguration.swift` | Speicherung der Serveradresse in App-Group-`UserDefaults`, Lesezugriff |
| `ios/Shared/Network/ServerAdresse.swift` | Normalisierung, ATS-Prüfung (lokal/öffentlich), IPv4/IPv6-Erkennung, `/api/info`-Prüfung |
| `ios/Shared/Network/TokenStore.swift` | Keychain-Verwaltung (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`), Zugriffsgruppe `$(AppIdentifierPrefix)me.krinke.lector.shared` |
| `ios/Lector/UI/EinrichtungsAnsicht.swift` | Eingabeformular für Adresse, Validierung, Error-Handling |
| `ios/Lector/UI/AnmeldeAnsicht.swift` | Modus `paperless`: Formular (Nutzername, Passwort, MFA-Code), Vier-Fehler-Unterscheidung, Feld-Erhaltung bei MFA. Modus `oidc`: Knopf „Mit KIT-Plattform anmelden“ |
| `ios/Shared/Network/WebAnmeldung.swift` | Protokoll `WebAnmeldung` (Anmeldefenster), `WebAnmeldungFehler`, `PKCEPaar` |
| `ios/Lector/UI/SystemWebAnmeldung.swift` | `ASWebAuthenticationSession` samt `presentationContextProvider` (nur App-Target) |
| `ios/Lector/UI/SitzungsModell.swift` | Zustandsverwaltung, Triggers für Ansicht-Wechsel, Start-Prüfung von `api_version` |
| `app/api.py` | Routen `GET /api/info`, `POST /api/v1/login`, `GET /api/v1/login/start`, `POST /api/v1/login/exchange`, `POST /api/v1/logout` |
| `app/auth.py` | `sign_app_token()`, `load_app_session()`, Bearer-Token-Weiche |
| `app/main.py` | Funktion `authenticate()` (gemeinsamer Kern mit HTML-Anmeldung) |
