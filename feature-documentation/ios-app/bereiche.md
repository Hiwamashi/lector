# Bereiche, Navigation und Live-Zentrale — iOS-App

**Zweck:** Die App zeigt je nach Funktionsauskunft des Dienstes die Reiter Eingang, Archiv, Rechnungen und Empfänger. Diese Seite beschreibt die gemeinsame Grundlage: die Reiter und ihre Sichtbarkeit (`BereichsModell`), die Stammdaten-Vorhaltung, die Navigation zwischen Bereichen (`Navigationsziele`, `ZielNavigation`) und die eine Live-Verbindung für alle Ansichten (`LiveZentrale`). Entstanden im Change `openspec/changes/ios-alltag/` (Decisions D1 und D7 in `design.md`, Requirements „Die App zeigt die Bereiche, die der Dienst anbietet“ und „Offene Ansichten aktualisieren sich von selbst“ in `specs/ios-alltag/spec.md`).

Die Bereiche selbst stehen in [archiv-und-pflege.md](archiv-und-pflege.md), [rechnungen-und-sevdesk.md](rechnungen-und-sevdesk.md) und [empfaenger-und-vorgang.md](empfaenger-und-vorgang.md).

## Dateien

| Datei | Inhalt |
|---|---|
| `ios/Lector/UI/HauptAnsicht.swift` | Rahmen der angemeldeten App: `TabView` mit je einem `NavigationStack` pro Reiter; startet und stoppt die `LiveZentrale` mit dem Vordergrund; räumt beim Start verwaiste Arbeitsordner auf |
| `ios/Lector/UI/BereichsModell.swift` | `enum Bereich` (`eingang`, `archiv`, `rechnungen`, `empfaenger`) und `BereichsModell`: Funktionsauskunft, Sichtbarkeit der Reiter, Stammdaten-Vorhaltung |
| `ios/Lector/UI/Gemeinsam/Navigationsziele.swift` | Hashable-Werte `DokumentZiel(paperlessId:)` und `RechnungsZiel(id:)` für `navigationDestination` |
| `ios/Lector/UI/Gemeinsam/ZielNavigation.swift` | `ViewModifier`, der die fehlenden Ziel-Registrierungen je Reiter-Stapel ergänzt |
| `ios/Lector/UI/Gemeinsam/AlltagsFehler.swift` | Meldungstexte für die Alltagsbereiche (`AlltagsFehler.text(fuer:)`) |
| `ios/Lector/UI/Gemeinsam/Ladezustand.swift` | `Ladezustand` (`unbekannt`, `laedt`, `bereit`, `fehler(String)`) und die gemeinsame Ladeanzeige `LadezustandInhalt` |
| `ios/Lector/Live/LiveZentrale.swift` | Die eine Verbindung zum Ereignisstrom; verteilt Meldungen an Abonnenten (`AsyncStream`) |
| `ios/Lector/Live/EreignisStrom.swift` | SSE-Verbindung zu `/events` mit Wiederaufbau; `StromMeldung` mit den Fällen `dokument`, `paperless`, `rechnung`, `empfaenger`, `wiederaufgebaut` |
| `ios/Lector/Netz/APIClient+Alltag.swift` | Aufrufe `funktionen()` (`GET /api/v1/features`) und `stammdaten()` (`GET /api/v1/masterdata`) sowie alle weiteren Alltag-Aufrufe |

## Reiter und Funktionsauskunft

`BereichsModell` hält die letzte Antwort von `GET /api/v1/features` in `funktionen`. Die Schlüssel, die die App auswertet:

| Schlüssel | Bedeutung in der App |
|---|---|
| `archive` | Reiter Archiv, Dokumentansicht, Vorgangs-Link „In Paperless ansehen“ |
| `invoices` | Reiter Rechnungen |
| `recipients` | Reiter Empfänger |
| `recipient_suggestions` | KI-Vorschlag im Reiter Empfänger; gilt nur zusammen mit `recipients` (`vorschlaegeAktiv`) |
| `sevdesk` | SevDesk-Abschnitt im Rechnungsdetail; gilt nur zusammen mit `invoices` (`sevdeskAktiv`) |

Regeln laut Code (`ios/Lector/UI/BereichsModell.swift`):

- Unbekannte Schlüssel ignoriert die App, fehlende gelten als `false`.
- Der Eingang erscheint immer. Die Tab-Leiste erscheint nur, wenn mindestens ein weiterer Bereich sichtbar ist (`HauptAnsicht`: `sichtbareBereiche.count > 1`). `HauptAnsicht` verwendet immer die `TabView`; mit nur dem Eingang blendet `.toolbarVisibility(.hidden, for: .tabBar)` die Leiste aus. So behält der Eingangs-`NavigationStack` seine Identität, und ein offener Vorgang springt nicht zurück, wenn `/features` erst später weitere Bereiche meldet. Ohne weitere Bereiche sieht die App aus wie vor `ios-alltag`.
- Abfrage: nach der Anmeldung (`vordergrund()`) und bei jeder Rückkehr in den Vordergrund, wenn noch nie gefragt wurde, die letzte Abfrage scheiterte oder älter als zehn Minuten ist (`BereichsModell.gueltigkeit` = 600 s). Parallele Aufrufe teilen sich eine Anfrage (`neuLaden()`).
- Scheitert eine Abfrage, bleibt ein früher geladener Stand sichtbar; `hinweis` nennt den Grund.
- Ein `feature_disabled` aus irgendeiner Anfrage ruft `pruefen(_:)` auf: Die Auskunft wird sofort neu geholt, der Reiter des abgeschalteten Bereichs verschwindet.

TODO: Die Spec verlangt, dass die App bei nicht erreichbarer Funktionsauskunft den Eingang zeigt (Requirement „Die App zeigt die Bereiche, die der Dienst anbietet“, Szenario „Dienst beim Start nicht erreichbar“). Der Code behält einen früher geladenen Stand bei. Offen: Ist das bewusst so gewollt? Die Spec-Formulierung gilt nur, wenn noch kein Stand vorliegt; das ist im Code nicht eindeutig geklärt.

## Stammdaten

`stammdatenLaden(erneuern:)` liefert `GET /api/v1/masterdata` (Korrespondenten, Dokumenttypen, Tags) und hält sie zehn Minuten vor, wie der Namens-Cache des Servers. Gleichzeitige Aufrufe teilen sich eine Anfrage. `erneuern: true` erzwingt eine neue Abfrage; das geschieht nach dem Anlegen neuer Namen (Dokument, Empfänger-Filter). `stammdatenVerwerfen()` leert den Vorrat.

## Navigation zwischen Bereichen

Verlinkungen über Bereiche hinweg öffnen das Ziel im aktuellen Stapel, der Reiter wechselt nicht. Zwei Werte tragen das Ziel:

- `DokumentZiel(paperlessId:)` führt zur `DokumentAnsicht`
- `RechnungsZiel(id:)` führt zum Rechnungsdetail

Die Zielansicht registriert ein Bereich nur einmal je Stapel. `ZielNavigation` (`.zielNavigation(client:bereiche:live:dokument:rechnung:)`) ergänzt die fehlenden Registrierungen. Aus `ios/Lector/UI/Gemeinsam/ZielNavigation.swift`:

| Reiter | Dokument | Rechnung | Vorgang |
|---|---|---|---|
| Eingang | hier | hier | hier |
| Archiv | Archiv | hier | hier |
| Rechnungen | hier | Liste | hier |
| Empfänger | hier | hier | hier |

`VorgangsZiel` (Verweis „Vorgang im Eingang“) registriert nur `ZielNavigation`, in jedem Reiter einmal; `DokumentAnsicht` registriert es nicht mehr selbst.

„Hier“ heißt: der Modifier registriert das Ziel selbst. „Archiv“ und „Liste“ heißt: die Ansicht des Reiters registriert es.

## Live-Zentrale

Die App hält genau **eine** SSE-Verbindung zu `/api/v1/events`, gehalten von `LiveZentrale` (Eigentümer ist `HauptAnsicht`):

- `starten()` beim Wechsel in den Vordergrund, `stoppen()` im Hintergrund. Abonnements bleiben dabei eingetragen.
- `abonnieren(_ arten: Set<Art>?)` liefert einen eigenen `AsyncStream<StromMeldung>`. `nil` heißt alle Meldungen.
- Die Arten: `dokument` (`doc:`), `paperless` (`pl:`), `rechnung` (`inv:`), `empfaenger` (`rec:`), `wiederaufgebaut`, `geloescht`.
- Ab dem zweiten `starten()` (Rückkehr aus dem Hintergrund, neuer Strom nach einem 401) verteilt die Zentrale einmal `.wiederaufgebaut` an alle Abonnenten, weil im Hintergrund Meldungen verloren gegangen sein können. Der erste Start tut das nicht.
- `geloescht(paperlessId)` kommt nie vom Dienst: `DokumentModell.loeschen()` verteilt sie lokal über `verteilen(_:)`, damit jede Ansicht ein Löschen kennt, auch wenn die Dokumentansicht ohne Rückruf geöffnet wurde (`ZielNavigation`).
- `batch:`-Meldungen ignoriert die App.

Regel für Abonnenten: zuerst `abonnieren`, dann laden, dann lesen. Wer erst nach dem Laden abonniert, verpasst Meldungen aus der Ladezeit. Nach `.wiederaufgebaut` (Verbindung war weg) muss ein Abonnent seinen Stand neu laden.

Verhalten je Modell, wie im Code gefunden:

| Modell | Reaktion auf Meldungen |
|---|---|
| `DokumentModell` | `pl:` mit der eigenen Kennung lädt neu (Formular offen: nur Hinweis). `.wiederaufgebaut` lädt neu. |
| `RechnungsModell` | `inv:` mit der eigenen Kennung lädt still neu. `.wiederaufgebaut` lädt still neu. `geloescht` mit der Paperless-Kennung der Rechnung setzt `verschwunden`; ebenso ein 404 `not_found` beim Laden. |
| `RechnungsListenModell` | `inv:` lädt genau diese Rechnung neu und ersetzt ihre Zeile. `.wiederaufgebaut` lädt die geladenen Zeilen neu. `geloescht` entfernt die Zeile mit dieser `paperless_id`. |
| `EmpfaengerModell` | `rec:` lädt die geladenen Seiten still neu, höchstens alle zwei Sekunden (`drossel`). `.wiederaufgebaut` lädt neu. `geloescht` entfernt die Zeile. |
| `ArchivModell` | Abonniert nur `geloescht` (`geloeschtBeobachten()`) und entfernt die Zeile; der Rückruf der Dokumentansicht im Archiv bleibt zusätzlich. |
| `HistorieModell` | Abonniert `doc:`-Meldungen (Vorgänge) und `.wiederaufgebaut`. `vordergrund()` lädt nur, wenn noch nichts geladen ist; die Rückkehr aus dem Hintergrund lädt das `.wiederaufgebaut` der Zentrale (einmal, nicht doppelt). |


### EreignisStrom

`EreignisStrom` (`ios/Lector/Live/EreignisStrom.swift`) liest die Ereignisse:

- `data: doc:<id>` → `.dokument`, `data: pl:<id>` → `.paperless`, `data: inv:<id>` → `.rechnung`, `data: rec:<id>` → `.empfaenger`
- andere Präfixe (z. B. `batch:`) und Kommentarzeilen werden ignoriert
- Bricht die Verbindung ab oder endet sie, baut der Strom sie mit diesen Wartezeiten wieder auf: 1, 2, 5, 10, 30 Sekunden; die letzte gilt für alle weiteren Versuche. Danach meldet er `.wiederaufgebaut`.
- Ein 401 beendet den Strom, weil die Sitzung dann abgelaufen ist.

## Fehlerfälle

- **Funktionsauskunft nicht erreichbar:** `hinweis` im `BereichsModell`; bei jeder Rückkehr in den Vordergrund erneut.
- **`feature_disabled` aus einer Anfrage:** Auskunft wird neu geholt, Reiter verschwindet.
- **Fehlertexte** (`AlltagsFehler.text(fuer:)`): `keinNetz` → „Keine Verbindung zum Lector-Dienst. Bitte prüfe das Netz und versuche es erneut.“; `paperless_unavailable` → „Paperless ist derzeit nicht erreichbar. Bitte versuche es später erneut.“; sonst die deutsche Meldung des Dienstes. `CancellationError` und `nichtAngemeldet` liefern `nil` (nichts anzeigen; die Wurzelansicht führt bei abgelaufener Sitzung zur Anmeldung).
- **Live-Verbindung weg:** automatischer Wiederaufbau mit wachsender Wartezeit; danach `.wiederaufgebaut`.

## Tests

- **Unit (Swift Testing):**
  - `ios/LectorTests/BereichsModellTests.swift`: Vor der ersten Antwort nur der Eingang; Erfolg mit allen Bereichen; unbekannte Schlüssel ignoriert, fehlende gelten als `false`; Zusatzfunktionen hängen an ihrem Bereich; Fehler mit Wiederholung bei Rückkehr in den Vordergrund; der letzte Stand bleibt sichtbar; eine Abfrage unter zehn Minuten wird nicht wiederholt; `feature_disabled` blendet den Bereich aus; parallele Aufrufe teilen sich eine Anfrage; Stammdaten zehn Minuten vorgehalten, erneuern lädt sofort, gleichzeitige Aufrufe teilen sich eine Anfrage.
  - `ios/LectorTests/LiveZentraleTests.swift`: Zwei Abonnenten bekommen jede Meldung aus einer Verbindung; Abonnement nach Sorten begrenzt; Wiederaufbau wird an alle gemeldet; Starten ist idempotent, Stoppen schließt die Verbindung, Abonnenten bleiben; beendete Abonnenten werden ausgetragen; ein 401 beendet den Strom.
  - `ios/LectorTests/EreignisStromTests.swift` (um `pl:`, `inv:`, `rec:` erweitert): Zeilenleser mit allen Präfixen und fremden Präfixen; Zeilen über mehrere Pakete; Wiederaufbau nach Abbruch und nach sauberem Ende; Wartezeiten 1, 2, 5, 10, 30 Sekunden.
  - `ios/LectorTests/AlltagsFehlerTests.swift`: Fehlertexte.
  - `ios/LectorTests/HistorieModellTests.swift` (geändert): Abonnement über die Zentrale.
- **UI (XCTest):** `ios/LectorUITests/BereicheUITests.swift` mit `testAlleBereicheZeigenVierReiter`, `testNurArchivZeigtEingangUndArchiv` und `testOhneBereicheBleibtNurDerEingang`. Gesteuert über `-UITEST_BEREICHE` (siehe [../../ios/README.md](../../ios/README.md)).

## Bekannte Grenzen

- Kein Offline-Speicher: Ohne Netz zeigen die Listen nur, was schon geladen ist; es gibt keine Zwischenspeicherung.
- Live nur im Vordergrund. Keine Hintergrundaktualisierung, keine Push-Mitteilungen.
- Nur die Reiter und der Hochformat-iPhone-Betrieb; ein eigenes iPad-Layout ist nicht vorgesehen (Nicht-Ziel laut `design.md`).
