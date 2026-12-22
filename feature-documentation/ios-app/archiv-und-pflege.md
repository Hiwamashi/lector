# Archiv und Pflege — iOS-App

**Zweck:** Der Reiter Archiv durchsucht die Paperless-Dokumente über `GET /api/v1/archive`. Von dort öffnet man die Dokumentansicht mit Vorschau der Datei, Bearbeiten der Kernfelder mit Konfliktschutz, Notizen und Löschen. Gehört zum Change `openspec/changes/ios-alltag/` (Gruppe 3; D3, D4, D5 in `design.md`; Requirements „Das Archiv ist in der App durchsuchbar“, „Die Dokumentansicht zeigt Dokument und Datei“, „Metadaten sind in der App mit Konfliktschutz bearbeitbar“, „Notizen und Löschen sind in der App möglich“ in `specs/ios-alltag/spec.md`).

Der Reiter gehört zu den Bereichen in [bereiche.md](bereiche.md). Die Schnittstelle dahinter steht in [../app-schnittstelle.md](../app-schnittstelle.md).

## Dateien

| Datei | Inhalt |
|---|---|
| `ios/Lector/UI/Archiv/ArchivModell.swift` | Listenmodell: Suche, Filter, Sortierung, Blättern (`page`), Stammdaten für die Filterauswahl |
| `ios/Lector/UI/Archiv/ArchivAnsicht.swift` | Reiter-Liste mit Suchfeld, Filtern, Trefferzahl und Nachladen am Listenende |
| `ios/Lector/UI/Archiv/ArchivFilterAnsicht.swift` | Filterblatt (Korrespondent, Dokumenttyp, Tags, Zeitraum) |
| `ios/Lector/UI/Dokument/DokumentModell.swift` | Modell der Dokumentansicht: Laden, Live-Folgen, Notizen, Löschen |
| `ios/Lector/UI/Dokument/DokumentAnsicht.swift` | Dokumentansicht: Felder, Notizen, Verweise, „Datei ansehen“, Bearbeiten, Löschen mit Rückfrage |
| `ios/Lector/UI/Dokument/MetadatenModell.swift` | Bearbeiten-Formular: Basisstand, Eingabe, geänderte Felder, Speichern mit Rückfrage/Konflikt/Feldfehler |
| `ios/Lector/UI/Dokument/MetadatenFormular.swift` | Formular der Kernfelder |
| `ios/Lector/UI/Dokument/NamenAuswahl.swift` | Auswahl aus den Stammdaten mit Suche; unbekannte Namen als „neu“ |
| `ios/Lector/UI/Gemeinsam/DateiBetrachter.swift` | Betrachter (PDFKit, Bild mit Zoom, nur Teilen) und temporäre Dateiablage `DateiAblage` |
| `ios/Lector/Netz/APIClient+Alltag.swift` | `archiv(_:)`, `dokument(paperlessId:)`, `dokumentSpeichern`, `notizAnlegen`, `notizLoeschen`, `dokumentLoeschen`, `datei(paperlessId:)`, `original(vorgangId:)` |

## Archiv (Liste)

`ArchivModell` baut die Anfrage aus `ArchivAbfrage`. Leere Werte gehen nicht mit:

| Parameter | Quelle in der App |
|---|---|
| `q` | Suchtext (getrimmt) |
| `correspondent`, `document_type` | Auswahl aus den Stammdaten (Kennung) |
| `tag` | mehrfach, je gewähltem Tag |
| `from`, `to` | Zeitraum als `Kalendertag` (`YYYY-MM-DD`) |
| `sort` | `-created` (Datum, neueste zuerst), `created` (älteste zuerst), `-added` (zuletzt hinzugefügt), `title` |
| `page` | ab 1 |

Ablauf:

- Jede Änderung an Suche, Filter oder Sortierung lädt die erste Seite neu (`sucheSetzen`, `sortierungWaehlen`, `filterSetzen`). Antworten veralteter Anfragen verwirft ein Generationszähler.
- `zuruecksetzen()` setzt Suche und Filter zurück; die Sortierung bleibt.
- `weitereLaden()` hängt die nächste Seite an. Weitere Seiten gibt es, solange `seite < gesamtSeiten` gilt. Zeilen, die schon geladen sind, werden nicht doppelt angehängt.
- Die Trefferzahl gilt für die gesamte Suche, nicht nur für die geladenen Seiten.
- Die Stammdaten für das Filterblatt lädt `stammdatenLaden()` (zehn Minuten vorgehalten, siehe [bereiche.md](bereiche.md)).

Tippt man auf ein Ergebnis, öffnet sich die Dokumentansicht (`DokumentZiel`). Beim Schließen meldet sie Änderungen zurück: `aktualisieren(_:)` gleicht die Zeile an, `entfernen(paperlessId:)` nimmt sie nach dem Löschen heraus.

## Dokumentansicht

`DokumentAnsicht(paperlessId:client:bereiche:live:)` lädt `GET /api/v1/paperless/{id}`. Sie zeigt Metadaten, Tags, Notizen und Empfänger und enthält Verweise:

- Rechnung in Lector: `NavigationLink(value: RechnungsZiel)`, wenn das Dokument zu einer Rechnung gehört
- Vorgang im Eingang: `VorgangVerweis` (lädt den Vorgang und zeigt seine Detailansicht)

Live: `DokumentModell.starten()` abonniert `LiveZentrale` mit `.paperless` und `.wiederaufgebaut`. Bei `pl:` mit der eigenen Kennung lädt das Modell neu. Ist das Formular geändert, überschreibt es nichts; es setzt nur den Hinweis „Dokument wurde geändert“ (`hinweis`).

Löschen: `loeschen()` setzt `geloescht`, ruft den Rückruf `geloescht` (Archivliste) und verteilt zusätzlich lokal `StromMeldung.geloescht(paperlessId)` über die `LiveZentrale`. Das erreicht auch Rechnungsliste, Rechnungsdetail, Empfängerliste und Archivliste, wenn die Dokumentansicht aus einem anderen Bereich über `ZielNavigation` geöffnet wurde (ohne Rückrufe). Die Archivliste beobachtet die Meldung selbst (`ArchivModell.geloeschtBeobachten()`). Den Verweis „Vorgang im Eingang“ (`VorgangsZiel`) registriert `ZielNavigation`, nicht die Dokumentansicht.

### Datei ansehen (DateiBetrachter)

„Datei ansehen“ öffnet `DateiBetrachter` mit `GET /api/v1/paperless/{id}/file`:

- PDF: `PDFView` (PDFKit) zum Blättern und Zoomen
- Bild (PNG, JPEG): Anzeige mit Zoom
- Andere Typen (etwa XML): „Keine Vorschau“, nur der Teilen-Knopf
- Teilen: `ShareLink` mit der Datei unter dem Namen aus `Content-Disposition`

Ablage: `DateiAblage` schreibt die Datei nach `<tmp>/lector-ansicht/<uuid>/<Name>`. Schließen des Betrachters löscht den Ordner. Beim Start der Hauptansicht entfernt `DateiAblage.verwaisteAufraeumen()` Ordner, die kein offener Betrachter hält (Absturz).

## Bearbeiten (MetadatenModell)

Bearbeitbar sind Titel, Datum (`created`), Korrespondent, Dokumenttyp, Tags und Archivnummer (`asn`).

Das Modell hält drei Dinge:

- `basis` und `modified`: Stand der letzten Dokumentansicht
- `eingabe`: die Formularwerte
- `geaendert`: Feldmenge aus dem Vergleich mit `basis`

Gesendet wird `PATCH /api/v1/paperless/{id}` mit `modified`, `orig` (der geladene Stand), `changes` (nur geänderte Felder) und `confirm_new`. Korrespondent und Dokumenttyp gehen als Name (leer heißt „keiner“), Tags als Kennungen bestehender Tags plus Namen neuer Tags. Eine Archivnummer, die keine ganze Zahl ist, geht gar nicht mit; die App meldet „Die Archivnummer muss eine ganze Zahl sein.“ am Feld.

Antworten des Dienstes:

| Antwort | Verhalten der App |
|---|---|
| 422 `needs_confirmation` | Rückfrage mit den neuen Namen (`details.new_names`). Bei Zustimmung dieselbe Anfrage mit `confirm_new: true` (`bestaetigen()`). Ablehnen verwirft nur die Rückfrage. |
| 409 `conflict` | `basis` wird der aktuelle Stand aus `details.current`. Felder aus `geaendert` behalten die eigene Eingabe, alle anderen übernehmen den neuen Stand. Ein Hinweis erscheint. Gespeichert wird erst beim nächsten Sichern. |
| 422 `invalid` | Meldungen aus `details.fields` erscheinen am Feld. Schlüssel: `title`, `created`, `correspondent`, `document_type`, `tags`/`tag_ids`/`new_tags`, `asn`. |

Nach einem erfolgreichen Speichern schließt sich das Formular und die Dokumentansicht zeigt den neuen Stand.

## Notizen und Löschen

- **Notiz anlegen:** `POST /api/v1/paperless/{id}/notes` mit `text`; die Antwort ist die Dokumentansicht mit der neuen Notiz.
- **Notiz löschen:** Rückfrage „Notiz löschen?“, dann `DELETE /api/v1/paperless/{id}/notes/{note_id}`.
- **Dokument löschen:** Rückfrage „„<Titel>“ löschen?“ mit dem Hinweis, dass das Dokument in den Papierkorb von Paperless wandert und dort wiederherstellbar ist, und dass Lector eine zugehörige Rechnung und die Empfänger-Zuordnung vergisst. Dann `DELETE /api/v1/paperless/{id}`. Die Ansicht kehrt zurück, die Liste entfernt die Zeile.

## Fehlerfälle

- **Paperless nicht erreichbar** (`paperless_unavailable`): fester Text „Paperless ist derzeit nicht erreichbar. Bitte versuche es später erneut.“ (`AlltagsFehler`), Fehlerfläche mit erneutem Versuch.
- **Keine Verbindung:** fester Text `keinNetz`.
- **Datei nicht abrufbar:** 415 `unsupported_type` und 404 `original_missing` landen als Text im Betrachter.
- **Konflikt, Rückfrage, Feldfehler:** siehe Tabelle oben; nichts wird ohne Zustimmung neu angelegt.
- **Abbruch durch die Person oder abgelaufene Sitzung:** keine Meldung (`AlltagsFehler` liefert `nil`).

## Tests

- **Unit (Swift Testing):**
  - `ios/LectorTests/ArchivModellTests.swift`: Laden mit Trefferzahl; Filter, Suche und Sortierung in der Query, jede Änderung lädt Seite 1; Zurücksetzen lässt die Sortierung stehen; Blättern hängt an, ohne Doppelte; veraltete Antwort überschreibt die neuere Suche nicht; `paperless_unavailable` mit festem Text und „Erneut versuchen“; Fehler beim Nachladen lässt die Liste stehen; `feature_disabled` stößt eine neue Funktionsabfrage an; Angleichen und Entfernen einer Zeile aus der Dokumentansicht.
  - `ios/LectorTests/DokumentModellTests.swift`: Laden; fester Text bei nicht erreichbarem Paperless; Live (nur die eigene Kennung lädt neu; ein Formular mit Änderungen bleibt und zeigt nur den Hinweis; ein unverändertes Formular übernimmt den neuen Stand); Speichern schließt das Formular; Notiz anlegen (getrimmt, leer abgelehnt) und Feldfehler der Notiz; Notiz löschen; Dokument löschen mit Fehlerfall; die Datei liegt nur während der Anzeige vor.
  - `ios/LectorTests/MetadatenModellTests.swift`: ohne Änderung wird nichts gesendet; nur geänderte Felder mit `orig` und `modified` vom geladenen Stand; Leeren als `null`, Tags als Kennungen plus neue Namen; `needs_confirmation` mit `confirm_new` und Ablehnen; `conflict` mit erhaltenen eigenen Feldern; `invalid` am Feld; Archivnummer, die keine Zahl ist, geht nicht hinaus; Neu-Kennzeichnung ohne Beachtung der Schreibweise; Netzfehler.
  - `ios/LectorTests/DateiBetrachterTests.swift`: Ablage unter dem Namen des Dienstes und Aufräumen; Art (PDF, Bild, sonst nur Teilen); Fehler des Dienstes, `original_missing` mit seiner Meldung; erneutes Laden nach Fehler; verwaiste Ordner werden entfernt, offene Betrachter nicht.
  - `ios/LectorTests/AlltagClientTests.swift`: Pfad, Methode, Query und Rumpf je Aufruf gegen `TransportAttrappe` (PATCH mit `orig`, `changes` und `modified`; Datei und Original mit Namen aus `Content-Disposition`; Fehlercodes `unsupported_type` und `original_missing`; 401 verwirft die Sitzung).
  - Testhilfen: `ios/LectorTests/ArchivTestHilfen.swift`, `ios/LectorTests/AlltagTestHilfen.swift`.
- **UI (XCTest):** `ios/LectorUITests/ArchivUITests.swift` mit `testArchivListeUndSuche`, `testArchivDokumentBearbeitenSpeichern`, `testArchivArchivnummerFehlerAmFeld`, `testArchivNotizAnlegen`, `testArchivDokumentLoeschen`. Die Antworten kommen aus `ios/Lector/App/UITest/UITestArchiv.swift` (siehe [../../ios/README.md](../../ios/README.md)).

## Bekannte Grenzen

- **Große Dateien:** `datei(paperlessId:)` liest die Datei vollständig in den Speicher (`Transport.senden` liefert `Data`). Bei üblichen Belegen unkritisch; ein Download direkt in eine Datei ist nicht umgesetzt (Risiko laut `design.md`).
- **Konflikt:** Felder, die die Person geändert hat, behalten ihre Eingabe; alle übrigen übernehmen den Stand aus Paperless. Gespeichert wird erst beim erneuten Sichern. Das deckt sich mit der Spec („Gleichzeitig in Paperless geändert“), und die Zusammenführung überschreibt eine fremde Änderung in demselben Feld, wie es das Web auch tut.
- **Löschen:** nur der Papierkorb in Paperless. Eine endgültige Löschung ist nicht Teil der App.
- **Keine Sammelaktionen**, kein Zwischenspeicher ohne Netz (Nicht-Ziele in `proposal.md`).
- **Stammdaten zusammenführen** gibt es nur im Web (`feature-documentation/paperless-integration/stammdaten-zusammenfuehren.md`); die App bietet es bewusst nicht an.
