# Empfänger und Vorgang — iOS-App

**Zweck:** Zwei Bereiche, die zusammengehören. Der Reiter Empfänger ordnet Paperless-Dokumenten einen Empfänger zu, mit KI-Vorschlag, wenn der Dienst ihn anbietet. Im Eingang führt das Detail eines Vorgangs zum abgelegten Dokument (Paperless) oder zum lokalen Original. Gehört zum Change `openspec/changes/ios-alltag/` (Gruppen 5.1 und 5.2; D3, D7, D9 in `design.md`; Requirements „Empfänger sind in der App zuordenbar“ und „Der Vorgang führt zum abgelegten Dokument“ in `specs/ios-alltag/spec.md`).

Die Schnittstelle dahinter steht in [../app-schnittstelle.md](../app-schnittstelle.md).

## Dateien

| Datei | Inhalt |
|---|---|
| `ios/Lector/UI/Empfaenger/EmpfaengerModell.swift` | Listenmodell: Suche, Filter „ohne Empfänger“, Blättern, Setzen, Vorschlag, Live |
| `ios/Lector/UI/Empfaenger/EmpfaengerAnsicht.swift` | Reiter-Liste mit Zeilen, Auswahl und Vorschlag |
| `ios/Lector/UI/Historie/DetailModell.swift` | Vorgangsdetail: Verknüpfungsstand, Ziel „In Paperless ansehen“ oder „Original ansehen“ |
| `ios/Lector/UI/Historie/DetailAnsicht.swift` | Vorgangsdetail im Eingang (mit den Links) |
| `ios/Lector/UI/Dokument/VorgangVerweis.swift` | Öffnet einen Vorgang aus der Dokumentansicht (`VorgangsZiel`) |
| `ios/Lector/Netz/APIClient+Alltag.swift` | `empfaenger(_:)`, `empfaengerSetzen`, `empfaengerVorschlag` |
| `ios/Lector/Netz/DTOs+Alltag.swift` | `EmpfaengerListeDTO` (`rows`, `options`, `fieldPresent`, `count`, `page`, `totalPages`), `EmpfaengerKIErgebnisDTO` |

## Empfängerliste

`GET /api/v1/recipients` mit `q` (Suche), `missing` (`true` bei „ohne Empfänger“) und `page` (ab 1).

- **Zeile:** Titel, Korrespondent, Datum, aktueller Empfänger, zwischengespeicherter KI-Vorschlag. Die Konfidenz erscheint als Prozentwert in Klammern, sonst gar nicht.
- **Optionen:** `options` liefert die wählbaren Bezeichnungen aus Paperless. Die App wählt nur daraus; ein neuer Name geht nicht.
- **Empfängerfeld fehlt:** `fieldPresent: false`. Die App zeigt dann einen Hinweis statt der Auswahl.
- **Blättern:** `weitereLaden()` hängt die nächste Seite an; doppelte Zeilen bleiben draußen.
- **Setzen:** Auswahl aus den Optionen oder „Entfernen“ sendet `PUT /api/v1/paperless/{id}/recipient` mit `{"recipient": "<Name>"}` bzw. `{"recipient": null}`. Die Zeile übernimmt den Stand aus der Antwort.
- **Ungültige Bezeichnung** (`invalid_recipient`): Meldung an der Zeile; die Liste lädt still neu, weil sich die Optionen in Paperless geändert haben können.

### KI-Vorschlag

Nur, wenn der Bereich `recipient_suggestions` aktiv ist (zusammen mit `recipients`).

- **Anfordern:** `POST /api/v1/paperless/{id}/recipient/suggestion`. Je nach Sicherheit wendet der Dienst den Vorschlag gleich an; danach lädt die App still neu, damit Empfänger und Vorschlag stimmen. Liefert der Dienst keinen Vorschlag, erscheint „Für dieses Dokument gibt es keinen Vorschlag.“
- **Anzeige:** Vorschlag mit Begründung (`reasoning`) und Sicherheit.
- **Übernehmen:** `vorschlagUebernehmen(id)` setzt die Bezeichnung des Vorschlags über denselben Weg wie „Setzen“.

Live: `EmpfaengerModell.betreiben()` abonniert `.empfaenger` und `.wiederaufgebaut`. Eine `rec:`-Meldung lädt die geladenen Seiten still neu, höchstens alle zwei Sekunden (`drossel`); Meldungen im Fenster führen zu genau einem Neuladen am Ende. Bei `.wiederaufgebaut` lädt die Liste neu. Für das stille Neuladen gilt eine Obergrenze von zehn Seiten.

## Vorgangsdetail im Eingang

`DetailModell` zeigt den Vorgang aus dem Eingang. Der Verknüpfungsstand (`paperless_link`) wird mit den Bezeichnungen des Webs benannt:

| Wert | Anzeige |
|---|---|
| `pending` | wartet |
| `linked`, `linked_by_name` | verknüpft |
| `not_found` | nicht gefunden |
| `missing` | nicht mehr vorhanden |
| leer | — |

Die Ziele:

- **„In Paperless ansehen“** (`DokumentZiel`, Dokumentansicht im Archiv): nur wenn alle drei Bedingungen gelten: Verknüpfung `linked` oder `linked_by_name`, `paperless_id` gesetzt und der Bereich `archive` aktiv. Der Bereich wird nur für einen verknüpften Vorgang abgefragt, und zwar einmal erfolgreich. Schlägt die Abfrage fehl, bleibt `archivAktiv` auf `false` und das Original ist der Weg.
- **„Original ansehen“** (`GET /api/v1/documents/{id}/original`) über `DateiBetrachter`. XML-Originale (E-Rechnungen) zeigen keine Vorschau, sondern nur „Teilen“.

Fehlt das Original (`original_missing`), zeigt der Betrachter die Meldung des Dienstes im Ladezustand.

## Fehlerfälle

- **Paperless nicht erreichbar:** fester Text aus `AlltagsFehler` (Liste, Vorschlag, Setzen).
- **`invalid_recipient`:** Meldung an der Zeile, Liste lädt neu.
- **Vorschlag scheitert:** Fehlermeldung an der Zeile (`zeilenFehler`).
- **Original fehlt** (`original_missing`): Meldung im Betrachter.
- **Verknüpfung `missing`** („nicht mehr vorhanden“): die Anzeige nennt den Stand; der Sprung in die Dokumentansicht entfällt, weil die Bedingung „verknüpft“ nicht zutrifft.

## Tests

- **Unit (Swift Testing):**
  - `ios/LectorTests/EmpfaengerModellTests.swift`: Laden (Zeilen, Optionen, Anzahl, Abfrage ohne Filter); Suche und „ohne Empfänger“ als `q` und `missing=true`, Zurücksetzen räumt beides; Blättern mit Seite 2 ohne Doppelte; Fehler (fester Text für Paperless, `feature_disabled` stößt die Auskunft an); Hinweis ohne Empfängerfeld (`field_present` `false`); Setzen, Entfernen mit `null`, `invalid_recipient` an der Zeile; Vorschlag anfordern und übernehmen; leerer Vorschlag als Hinweis; ohne `recipient_suggestions` kein Vorschlag; veraltete Antwort; Live `rec:` gedrosselt, ein Neuladen am Ende des Fensters.
  - `ios/LectorTests/DetailModellTests.swift`: Verlauf in zeitlicher Reihenfolge; „freigeben“ und „verwerfen“ (`release`, `discard`); 409 mit Hinweis und Nachladen; anderer Fehler ohne 409-Hinweis; Verknüpfung: „In Paperless ansehen“ mit Archiv, Original ohne Archiv, nicht verknüpft ohne Funktionsauskunft, Auskunft nicht erreichbar, Bezeichnungen wie im Web, `original_missing`.
- **UI (XCTest):** `ios/LectorUITests/EmpfaengerUITests.swift` mit `testEmpfaengerSetzen`, `testEmpfaengerEntfernen`, `testVorschlagUebernehmen`, `testVorschlagAnfordernNurMitFunktion`, `testFilterOhneEmpfaenger`. Antworten aus `ios/Lector/App/UITest/UITestEmpfaenger.swift`.

## Bekannte Grenzen

- **Keine neuen Empfänger in der App:** Auswahl nur aus den Optionen von Paperless.
- **Kein Offline-Betrieb** und kein Zwischenspeicher.
- **Kein Hintergrund-Refresh**; Live nur im Vordergrund.
- **Der KI-Vorschlag** wird nur angezeigt oder übernommen; die App bewertet ihn nicht selbst.

TODO: Die Spec (Szenario „Original nicht mehr vorhanden“) verlangt den Text „Das Original ist nicht mehr vorhanden.“. Im Code wird der Text des Dienstes angezeigt (`AlltagsFehler` kennt dafür keinen festen Text). Ob der Dienst diesen Wortlaut liefert, ist hier nicht verifiziert.
