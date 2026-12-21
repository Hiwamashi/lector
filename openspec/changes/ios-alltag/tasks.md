# Tasks

Prüfbefehle:
- **Unit-Tests:**
  `xcodebuild -project ios/Lector.xcodeproj -scheme Lector -destination 'platform=iOS Simulator,name=iPhone 17 Pro' test`
- **UI-Tests:** dasselbe mit `-scheme LectorUITests`.
- **Release-Build ohne Warnungen:**
  `cd ios && xcodebuild -scheme Lector -configuration Release -destination 'generic/platform=iOS Simulator' SWIFT_TREAT_WARNINGS_AS_ERRORS=YES build`

Server-Tests laufen mit `uv run pytest`, Lint mit `uv run ruff check`. Nach neuen Dateien in
`ios/` muss `cd ios && xcodegen generate` laufen.

## 1. Server-Ergänzungen (D8, D9)

- [x] 1.1 `GET /api/v1/invoices`: Parameter `limit` (1 bis 200, Standard 200) und `offset` (ab 0) ergänzen, beide begrenzen. `overview_context` bekommt optional `limit` und `offset`. Die Schnittstelle lädt `limit + 1` und meldet `truncated` genau. `offset` kommt in die Antwort. Eindeutiger Nachrang `id` in der Sortierung. Prüfen: neue Tests in `tests/test_api_invoices.py` für zweite Seite, Begrenzung, unveränderten Aufruf und überlappungsfreie Seiten bei gleichem Datum. Bestehende Tests der Web-Übersicht bleiben grün.
- [x] 1.2 `DocumentOut` um `paperless_id` und `paperless_link` ergänzen, in Liste und Detail. Prüfen: Tests in `tests/test_api*.py` für einen verknüpften und einen laufenden Vorgang. Die bisherigen Felder bleiben unverändert.
- [x] 1.3 `feature-documentation/app-schnittstelle.md` nachziehen: Blättern der Rechnungsliste, neue Vorgangsfelder, Beispiele. Prüfen: Die Doku nennt alle neuen Parameter und Felder. `uv run pytest` und `uv run ruff check` sind grün.

## 2. App-Grundlagen: Netz, Fehler, Bereiche, Live

- [x] 2.1 `Anfrage.fehler` liest `details` als rohes JSON (`JSONWert`). `FehlerCode` bekommt die neuen Codes aus D2. Prüfen: Unit-Tests in `DekodierungTests`/`APIClientTests` für `conflict` mit `details.current`, `needs_confirmation` mit `new_names`, `invalid` mit `fields` und unbekannte Codes.
- [x] 2.2 DTOs für Alltag in `Lector/Netz/`: Funktionsauskunft, Archiv, Stammdaten, Dokumentansicht, Rechnung (Liste und Detail mit SevDesk), Export-Ausgang, SevDesk-Stand, Empfänger. Dazu der Typ `Kalendertag` für `YYYY-MM-DD` und die neuen Vorgangsfelder in `DokumentDTO` (optional, damit alte Server lesbar bleiben). Prüfen: Dekodier-Tests mit den Beispielen aus `app-schnittstelle.md`.
- [x] 2.3 Aufrufe als `extension APIClient`: Archiv, Stammdaten, Dokument laden, PATCH, Notizen, Löschen, Datei und Original herunterladen, Rechnungen, Zahldaten, überwiesen, Export, Abgleich, SevDesk-Stand und -Abruf, Empfänger. Prüfen: `APIClientTests` prüfen Pfad, Methode, Query und Rumpf je Aufruf gegen `TransportAttrappe`.
- [x] 2.4 `AlltagsFehler.text(fuer:)`: feste Texte für `keinNetz` und `paperless_unavailable`, sonst die Meldung des Dienstes. Prüfen: Unit-Tests.
- [x] 2.5 `BereichsModell`: Funktionsauskunft nach der Anmeldung und im Vordergrund (erneut nach Fehler oder nach mehr als 10 Minuten); Stammdaten 10 Minuten vorhalten und neu laden lassen; ein `feature_disabled` stößt eine neue Abfrage an. Prüfen: Unit-Tests für Erfolg, Fehler mit Wiederholung, unbekannte und fehlende Schlüssel.
- [x] 2.6 `LiveZentrale` (D7): `EreignisStrom` aus `HistorieModell` herauslösen und mit dem Vordergrund starten und stoppen. `StromMeldung` bekommt `.paperless`, `.rechnung` und `.empfaenger`. Abonnenten erhalten die Meldungen über `AsyncStream`. `HistorieModell` abonniert. Prüfen: `EreignisStromTests` um die neuen Präfixe erweitert, neue Tests für die Verteilung an zwei Abonnenten. Bestehende `HistorieModellTests` bleiben grün.
- [x] 2.7 `HauptAnsicht` als `TabView` mit Eingang, Archiv, Rechnungen und Empfänger (je ein `NavigationStack`), Reiter nach `BereichsModell`. Einstellungen in jedem Reiter, „Beleg übergeben“ im Eingang. Gemeinsamer `DateiBetrachter` (D5) mit Aufräumen verwaister Ordner beim Start. Prüfen: Die bisherigen UI-Tests (Anmeldung, Historie, Erfassung) bleiben grün. Neuer UI-Test mit `-UITEST_BEREICHE` zeigt vier bzw. nur einen Reiter.

## 3. Archiv und Dokument

- [ ] 3.1 `ArchivModell` und `ArchivAnsicht`: Suche (verzögert), Filter für Korrespondent, Dokumenttyp, Tags und Zeitraum mit Auswahl aus den Stammdaten, Sortierung, Trefferzahl, Nachladen am Listenende, sichtbare Filter mit „Zurücksetzen“, Fehlerfläche mit „Erneut versuchen“. Prüfen: Unit-Tests für Filter in der Query, Blättern, veraltete Antworten und `paperless_unavailable`.
- [ ] 3.2 `DokumentModell` und `DokumentAnsicht`: alle Felder, Notizen, Empfänger, Verweise auf Rechnung und Vorgang, „Datei ansehen“ über den `DateiBetrachter` (PDFKit bzw. Bild, `ShareLink`, Löschen beim Schließen). Live: Bei `pl:` neu laden oder nur Hinweis bei offenem Formular. Prüfen: Unit-Tests für Laden, Live-Neuladen und Löschen der temporären Datei.
- [ ] 3.3 `MetadatenModell` und Bearbeiten-Formular (D4): Diff gegen `basis`, Auswahl mit Suche für Korrespondent, Dokumenttyp und Tags, Kennzeichnung neuer Namen, Bestätigungsdialog, Konflikt-Zusammenführung mit Hinweis, Feldfehler am Feld, Archivnummer und Datum. Prüfen: Unit-Tests für nur geänderte Felder, `needs_confirmation` mit erneutem Senden, `conflict` (eigene Felder bleiben, übrige vom neuen Stand) und `invalid` (ASN-Meldung am Feld).
- [ ] 3.4 Notizen anlegen und löschen, Dokument löschen mit Rückfrage (Titel und Folgen), danach Rückkehr und Entfernen aus der Archivliste. Prüfen: Unit-Tests. UI-Test „Archiv → Dokument → Bearbeiten → Speichern“ und „Notiz anlegen“ gegen `UITestTransport`.

## 4. Rechnungen und SevDesk

- [x] 4.1 `RechnungsListenModell` und Ansicht: Suche, „offen“ vorausgewählt, Sortierung, Nachladen mit `offset` in Seiten zu 100, bis `truncated` `false` ist. Live: Zeile bei `inv:` ersetzen. Prüfen: Unit-Tests für zweite Seite, Ende der Liste und Entfernen einer als überwiesen markierten Rechnung bei „offen“.
- [x] 4.2 GiroCode (D6): QR aus `epc_payload` mit Fehlerkorrektur M, Hinweis je `giro_status` ohne Text. Prüfen: Unit-Test liest den Code mit `CIDetector` zurück und vergleicht ihn mit dem EPC-Text.
- [x] 4.3 `RechnungsModell` und Detail: Zahldaten einzeln kopierbar, Zahldaten-Formular (Betrag mit deutschem Dezimalkomma), „überwiesen“ setzen und zurücknehmen, Verweis auf die Dokumentansicht. Live bei `inv:`. Prüfen: Unit-Tests für Speichern, ungültige IBAN (kein GiroCode, Hinweis) und Umschalten von „überwiesen“.
- [x] 4.4 SevDesk-Abschnitt (nur mit Bereich `sevdesk`): Stand, Einstufung, Abgleich, Sperren. Export mit allen Ausgängen (`needs_confirmation` → Rückfrage → `confirm: true`; `blocked` mit Gründen; `uncertain` sperrt den Knopf). Kandidaten bestätigen oder verwerfen (`match_not_open` → neu laden). SevDesk-Stand mit „Neu abrufen“. Prüfen: Unit-Tests je Export-Ausgang und für beide Entscheidungen. UI-Test „Rechnung → GiroCode sichtbar → überwiesen“.

## 5. Empfänger und Vorgang

- [ ] 5.1 `EmpfaengerModell` und Ansicht: Suche, „ohne Empfänger“, Blättern, Auswahl aus `options` (auch Entfernen), Hinweis ohne Empfängerfeld, KI-Vorschlag anfordern und übernehmen (nur mit `recipient_suggestions`) mit Sicherheit und Begründung. Live bei `rec:`, gedrosselt. Prüfen: Unit-Tests für Setzen, `invalid_recipient` und Übernahme eines Vorschlags. UI-Test „Empfänger setzen“.
- [ ] 5.2 Vorgangsdetail im Eingang: Stand der Verknüpfung mit den Web-Bezeichnungen, „In Paperless ansehen“ (D9-Bedingungen), sonst „Original ansehen“ über den `DateiBetrachter` mit Meldung bei `original_missing`. Prüfen: `DetailModellTests` erweitert für alle drei Fälle.

## 6. Abschluss

- [ ] 6.1 Doku: neue Seiten unter `feature-documentation/ios-app/` (Bereiche, Archiv und Pflege, Rechnungen und SevDesk, Empfänger, Live), `ios/README.md` (Ordner, Startargumente der UI-Tests), `prd/PROGRESS.md` (Abschnitt `ios-alltag`, Hinweis auf erledigtes Blättern). Prüfen: Jede neue Ansicht und jedes neue Startargument ist dokumentiert.
- [ ] 6.2 Vollständiger Prüflauf: Unit-Tests, UI-Tests, Release-Build ohne Warnungen, `uv run pytest`, `uv run ruff check`. Prüfen: alle grün, Zahlen in PROGRESS eingetragen.
- [ ] 6.3 Rollout Server: PR, Merge nach Freigabe, Deploy über Komodo, Stichprobe `/api/v1/invoices?open=true&limit=100&offset=100` und ein Vorgang mit `paperless_id`. Prüfen: Antworten wie spezifiziert, Ergebnis in tasks.md und PROGRESS vermerkt.
- [ ] 6.4 TestFlight: `CURRENT_PROJECT_VERSION` erhöhen, Archiv bauen und nach Freigabe hochladen. Geräteabnahme nach `feature-documentation/ios-app/abnahme.md`, um die neuen Bereiche ergänzt: GiroCode mit einer Banking-App einlesen, Bearbeiten mit Konflikt, Export mit Rückfrage. Prüfen: Build bei TestFlight verarbeitet, Abnahme-Ergebnis dokumentiert.

## Workflow follow-up

- Change archivieren (`openspec archive ios-alltag -y`), PR für Archiv und Doku.
- Danach: `korrespondenten-zusammenfuehren`.
