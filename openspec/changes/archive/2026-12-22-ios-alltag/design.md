# Design

## Context

Siehe proposal.md, „Why“. Ausgangslage:

- **App (`ios/`):**
  - SwiftUI ab iOS 26 und Swift 6. Das Projekt wird mit XcodeGen erzeugt.
  - Rund 3000 Zeilen App-Code.
  - Eine `NavigationStack`-Hauptansicht mit Historie, Detail, Erfassung und Einstellungen.
- **Netz:**
  - `APIClient` (`Shared/Network`) sendet Anfragen mit Bearer-Schlüssel.
  - Ein 401 verwirft die Sitzung.
  - `Anfrage.fehler` liest `error.code` und `error.message`, aber nicht `details`.
- **Live:**
  - `EreignisStrom` hat eine SSE-Verbindung mit Wiederaufbau.
  - Er gehört dem `HistorieModell` und wertet nur `doc:` aus.
- **Modelle:**
  - `@Observable`-Klassen mit Generationszähler gegen veraltete Antworten (`HistorieModell`).
  - Unit-Tests (Swift Testing) mit `TransportAttrappe`.
  - UI-Tests (XCTest) mit `UITestTransport`, gesteuert über Startargumente (`UITestStart`).
- **Schnittstelle:**
  - Seit `app-schnittstelle-alltag` deckt sie alle Alltagsfunktionen ab.
  - Es fehlen nur zwei Dinge: Blättern in der Rechnungsliste und der Paperless-Bezug eines Vorgangs.
  - Intern gibt es beides schon: `Repository.list_invoices(offset=…)` und
    `Document.paperless_id` bzw. `paperless_link`.
- **Einschränkung:** Es gibt keinen Zwischenspeicher ohne Netz (`ios-app`, „Ohne Verbindung wird
  nichts zwischengespeichert“). Das gilt weiter.

## Goals / Non-Goals

**Goals:**

- Ein Muster für alle neuen Bereiche: Listenmodell, Detailmodell, typisierte Aufrufe, ein
  gemeinsamer Fehlerweg.
- Eine einzige SSE-Verbindung für alle Ansichten.
- Die Server-Ergänzungen bleiben additiv. Alte App-Versionen laufen unverändert weiter.

**Non-Goals:**

- Kein eigener Offline-Speicher, keine Hintergrundaktualisierung, keine Push-Mitteilungen.
- Keine Sammelaktionen: KI-Stapel, Sammelexport, Filter für Dubletten und Prüfung aus der Web-Übersicht.
- Kein iPad- oder Mac-eigenes Layout. Die Ansichten passen sich nur über SwiftUI an.
- Keine Änderung an Anmeldung, Einrichtung, Erfassung und Share Extension.

## Decisions

### D1: Reiter statt einem Stapel, Bereiche aus `/api/v1/features`

`HauptAnsicht` wird eine `TabView` mit je einem `NavigationStack` pro Reiter: Eingang, Archiv,
Rechnungen, Empfänger. Ein neues `BereichsModell` hält die Antwort von `/api/v1/features`. Es
lädt sie nach der Anmeldung und bei jeder Rückkehr in den Vordergrund, wenn die letzte Abfrage
fehlschlug oder älter als zehn Minuten ist.

- Unbekannte Schlüssel ignoriert die App. Fehlende gelten als `false`.
- Einstellungen und „Beleg übergeben“ bleiben in der Werkzeugleiste des Eingangs. Die Einstellungen
  erreicht man zusätzlich in jedem Reiter.
- Verlinkungen über Bereiche hinweg, etwa vom Dokument zur Rechnung, öffnen das Ziel im aktuellen
  Stapel (`navigationDestination`). Der Reiter wechselt dabei nicht, damit „Zurück“ erwartbar bleibt.

*Alternative:* Seitenleiste oder ein Menü in der Hauptansicht. Das ist auf dem iPhone umständlich.
Vier Bereiche passen in Reiter.

### D2: Aufrufe als Erweiterungen von `APIClient` im App-Target

Die neuen Endpunkte kommen als `extension APIClient` in `Lector/Netz/` (Archiv, Dokument,
Rechnungen, Empfänger, SevDesk, Bereiche), die DTOs in `Lector/Netz/DTOs+Alltag.swift`. `Shared/`
bleibt klein, denn die Share Extension braucht diese Aufrufe nicht.

- `Anfrage.fehler` liest zusätzlich `details` als rohes JSON (`[String: JSONWert]`).
- `FehlerCode` bekommt die neuen Codes: `feature_disabled`, `paperless_unavailable`,
  `paperless_forbidden`, `conflict`, `needs_confirmation`, `invalid`, `invalid_recipient`,
  `match_not_open`, `original_missing`, `unsupported_type` und `internal_error`.
- Datumswerte ohne Zeit (`YYYY-MM-DD`) werden als eigener Typ `Kalendertag` gelesen, nicht als
  `Date`. So verschiebt keine Zeitzone den Tag.
- `JSONKodierung` wird dafür nicht verändert.

*Alternative:* ein zweiter Client oder ein generischer Endpunkt-Katalog. Beides ist mehr Code ohne
Nutzen. Das bisherige Muster mit `anfrage<T>` reicht aus.

### D3: Ein Muster für Listen und Details

Jede Liste hat ein `@Observable`-Modell mit diesen Teilen:

- Filterzustand
- `ladezustand` (`unbekannt`, `laedt`, `bereit`, `fehler(text)`)
- Zeilen
- `weitereVerfuegbar`
- Generationszähler wie im `HistorieModell`

Blättern läuft je Endpunkt verschieden:

| Bereich | Blättern |
|---|---|
| Archiv | `page` |
| Empfänger | `page` |
| Rechnungen | `offset` mit Seiten zu 100 |

Den Fehlertext bildet eine gemeinsame Funktion `AlltagsFehler.text(fuer:)`. Sie übernimmt die
deutsche Meldung des Dienstes und hat feste Texte für `keinNetz` und `paperless_unavailable`.
Bei `nichtAngemeldet` greift wie bisher die Sitzung.

### D4: Bearbeiten mit Basisstand und eigener Änderungsliste

`MetadatenModell` hält drei Dinge:

- `basis`: `metadata` und `modified` aus der letzten Dokumentansicht
- `eingabe`: die Formularwerte
- `geaendert`: eine abgeleitete Feldmenge aus dem Vergleich von `eingabe` und `basis`

Speichern sendet `orig = basis.metadata`, `modified` und nur die geänderten Felder. Je nach
Antwort:

| Antwort | Verhalten |
|---|---|
| 422 `needs_confirmation` | Dialog mit `details.new_names`. Bei Zustimmung wird dieselbe Anfrage mit `confirm_new: true` gesendet. |
| 409 `conflict` | `basis` wird `details.current`. Die Felder in `geaendert` behalten ihren eingegebenen Wert, alle anderen übernehmen den neuen Stand. Ein Hinweis erscheint. Gespeichert wird erst beim nächsten Tippen auf Sichern. |
| 422 `invalid` | `details.fields` erscheint am jeweiligen Feld (Schlüssel wie im Web: `title`, `created`, `asn`, `tags`, …). |

Neue Namen:

- Korrespondent und Dokumenttyp gehen als Name. Der Dienst löst ihn auf oder legt ihn nach
  Bestätigung an.
- Neue Tags gehen in `new_tags`. Die Auswahl hält bestehende Tags als Kennungen und neue als Namen.

Die Stammdaten (`/api/v1/masterdata`) hält das `BereichsModell` zehn Minuten vor, wie der
Namens-Cache des Servers. Nach dem Anlegen neuer Namen lädt es sie sofort neu.

*Alternative:* bei einem Konflikt einfach neu laden und die Eingabe verwerfen. Das widerspricht der
Spec und dem Web.

### D5: Datei ansehen über eine temporäre Datei und PDFKit

Die Datei kommt über `GET /api/v1/paperless/{id}/file` mit Bearer-Schlüssel und geht in eine
temporäre Datei unter `FileManager.temporaryDirectory/lector-ansicht/<uuid>/`.

- PDFs zeigt die App mit `PDFView` (PDFKit) in einem `UIViewRepresentable`, Bilder mit
  `Image` und Zoom.
- Ein `ShareLink` gibt die Datei unter dem Namen aus `Content-Disposition` weiter.
- Beim Schließen löscht die App den Ordner.
- Beim Start der Hauptansicht räumt sie verwaiste Ordner weg, wie bei der Erfassung.

Das lokale Original eines Vorgangs (`/api/v1/documents/{id}/original`) läuft über denselben
Betrachter. Ein XML-Original bietet die App nur zum Teilen an.

*Alternative:* `QLPreviewController`. Er braucht ebenso eine Datei und lässt sich in SwiftUI
schlechter steuern. Ein `WKWebView` müsste den Schlüssel als Header setzen und brächte
Cookie-Fragen mit sich.

### D6: GiroCode lokal aus dem EPC-Text

`CIFilter.qrCodeGenerator()` erzeugt den Code aus `epc_payload`:

- Eingabe in UTF-8
- `correctionLevel = "M"`, wie der EPC-Standard es verlangt
- Skalierung ohne Interpolation, weiße Ruhezone

Die App prüft den Inhalt nicht selbst. Der Server liefert `epc_payload` nur für gültige Zahldaten.
Fehlt er, nennt die App den Grund über `giro_status`:

| `giro_status` | Anzeige |
|---|---|
| `failed` | „Zahldaten ungültig“ |
| `none` | „Keine Zahldaten erkannt“ |

Ein Unit-Test liest den erzeugten Code mit `CIDetector` zurück und vergleicht ihn mit dem Text.

### D7: Eine SSE-Verbindung, verteilt an alle Ansichten

Der `EreignisStrom` wandert aus dem `HistorieModell` in eine `LiveZentrale`, die der
`HauptAnsicht` gehört. Die Zentrale startet und stoppt den Strom mit dem Vordergrund und verteilt
die Meldungen an Abonnenten (je ein `AsyncStream`).

- `StromMeldung` bekommt drei neue Fälle: `.paperless(id)`, `.rechnung(id)` und `.empfaenger(id)`.
- `batch:` ignoriert die App weiterhin.

So reagieren die Modelle:

| Modell | Reaktion |
|---|---|
| `HistorieModell` | Abonniert nur Vorgänge. Das Verhalten bleibt gleich, auch bei `.wiederaufgebaut`. |
| Dokumentansicht | Lädt bei passender `pl:`-Kennung neu. Ist das Formular geändert, setzt sie nur den Hinweis „Dokument wurde geändert“ und überschreibt nichts (Spec). |
| Rechnungsdetail und -liste | Laden bei `inv:` die betroffene Rechnung neu. Die Liste ersetzt die Zeile, ohne neu zu sortieren. |
| Empfängerliste | Lädt bei `rec:` still die aktuelle Seite neu, gedrosselt auf höchstens alle zwei Sekunden. |

*Alternative:* je Ansicht eine eigene SSE-Verbindung. Das sind mehrere offene Verbindungen und
doppelter Wiederaufbau.

### D8: Server: `limit` und `offset` für die Rechnungsliste

`GET /api/v1/invoices` bekommt `limit` (1 bis 200, Standard 200) und `offset` (ab 0). Beide
werden begrenzt, nicht abgelehnt, wie bei `/api/v1/documents`.

- `overview_context` bekommt die optionalen Parameter `limit` und `offset`. Das Web ruft ohne
  sie auf und bleibt unverändert.
- Die Schnittstelle lädt `limit + 1` Zeilen und schneidet die letzte ab. Dadurch ist
  `truncated` genau dann `true`, wenn weitere folgen.
- Die Antwort nennt zusätzlich `offset`.

Die Python-Filter des Webs (`needs_python`) nutzt die Schnittstelle nicht. Blättern geht deshalb
immer über SQL. Die Sortierung braucht einen eindeutigen Nachrang (`id`), damit Seiten sich nicht
überlappen. Das wird geprüft und bei Bedarf in `Repository.list_invoices` ergänzt.

### D9: Server: Paperless-Bezug am Vorgang

`DocumentOut` bekommt `paperless_id: int | None` und `paperless_link: str | None`. Die Werte
stehen schon am `Document`. Es gibt keine Abfrage bei Paperless.

Die App zeigt „In Paperless ansehen“ nur, wenn alle drei Bedingungen gelten:

- `paperless_link` ist `linked` oder `linked_by_name`
- `paperless_id` ist gesetzt
- der Bereich `archive` ist aktiv

Die Bezeichnungen der Zustände übernimmt sie aus dem Web (`paperless_link_labels`).

### D10: Tests

**Unit-Tests (Swift Testing):**

- Für jedes neue Modell gegen `TransportAttrappe`: Laden, Blättern, Fehlertexte, veraltete Antworten.
- Für das Bearbeiten: Diff, Bestätigung, Konflikt-Zusammenführung, Feldfehler.
- Export-Ausgänge.
- GiroCode-Rundlauf.
- Verteilung der `LiveZentrale`.

**UI-Tests:**

- `UITestTransport` liefert für die neuen Endpunkte feste Antworten.
- Das neue Startargument `-UITEST_BEREICHE <liste>` steuert die Funktionsauskunft.
- Abläufe: Reiter sichtbar oder verborgen; Archiv → Dokument → Bearbeiten → Speichern;
  Rechnung → GiroCode → überwiesen; Empfänger setzen.

**Server:** pytest für Blättern, Begrenzung, unveränderten Aufruf und die Vorgangsfelder.

## Risks / Trade-offs

- [Großer Change, viel neue Oberfläche] → Die Aufgaben sind nach Bereichen geschnitten.
  Grundlagen (Netz, Live, Reiter) kommen zuerst, danach lassen sich die Bereiche parallel bauen.
- [Große PDFs belasten den Speicher, weil `Transport.senden` `Data` liefert] → Für die Ansicht
  reicht das bei üblichen Belegen. Ein Download direkt in eine Datei ist möglich, wenn es nötig wird.
- [Stammdaten mit Hunderten Korrespondenten (aktuell 280)] → Die Auswahl hat ein Suchfeld und
  zeigt Treffer erst ab einer Eingabe oder als kurze Liste. Keine schwere Liste beim Öffnen.
- [Konflikt-Zusammenführung überschreibt eine fremde Änderung im selben Feld] → Das ist gewollt
  und wie im Web. Der Hinweis nennt das, und die Person sieht den neuen Stand, bevor sie speichert.
- [Doppelte Exporte] → Ein `uncertain`-Ausgang sperrt den Export-Knopf. Während eine Anfrage
  läuft, ist der Knopf ebenfalls gesperrt.
- [Die Funktionsauskunft ist veraltet, ein Bereich wurde inzwischen abgeschaltet] → Ein
  `feature_disabled` aus einer Anfrage lädt die Auskunft neu und blendet den Reiter aus.

## Migration Plan

1. **Server:**
   - Die Server-Ergänzungen (D8, D9) gehen zuerst live.
   - Sie sind additiv, die TestFlight-Version 0.1.0 (4) bleibt lauffähig.
   - Ablauf: PR, Image, Deploy über Komodo, Stichprobe der neuen Parameter.
2. **App:**
   - `CURRENT_PROJECT_VERSION` erhöhen.
   - Archiv erstellen und zu TestFlight hochladen. Der Upload ist ein externer Schritt und läuft
     erst nach Freigabe.
3. **Rückweg:**
   - Server: Die Felder und Parameter können bleiben, alte Clients ignorieren sie.
   - App: Den vorherigen TestFlight-Build wieder verteilen.

## Open Questions

- Soll die App einen GiroCode zusätzlich als Bild teilen können, etwa für eine Banking-App auf
  demselben Gerät? Für die Spec ist das unerheblich und lässt sich nach der Abnahme entscheiden.
