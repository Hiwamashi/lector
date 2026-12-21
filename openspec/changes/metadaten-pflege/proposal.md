# Proposal

## Why

Prämisse seit 2026-12-20: Im Alltag nutzt man nur noch Lector, Paperless ist das Backend. Seit
`dokument-archiv` findet man jedes Dokument in Lector. Wer aber einen falschen Titel, einen
fehlenden Korrespondenten oder ein fehlendes Tag korrigieren will, muss weiter nach Paperless
wechseln. Dasselbe gilt fürs Löschen von Fehlscans und Dubletten. Dieser Change schließt die
Lücke. Im Explore beschlossen: Lector bearbeitet die Metadaten und löscht Dokumente. Bei
Stammdaten gilt Variante B: Beim Bearbeiten kann man vorhandene Einträge wählen und neue anlegen.
Umbenennen, Regeln und Berechtigungen bleiben in Paperless.

## What Changes

- Die Dokumentansicht (Seite und Seitenleiste) bekommt einen **Bearbeiten**-Modus für Titel,
  Ausstellungsdatum, Korrespondent, Dokumenttyp, Tags und Archivnummer (ASN). Gespeichert wird
  in Paperless, nur die geänderten Felder werden übertragen.
- **Neue Stammdaten beim Bearbeiten:** Ein Korrespondent, Dokumenttyp oder Tag, den es noch nicht
  gibt, kann direkt angelegt werden. Lector legt ihn ohne automatische Zuordnung an (Zuordnung
  „Keine“), damit Lector keine Regeln einführt.
- **Konfliktschutz:** Hat jemand das Dokument seit dem Öffnen des Formulars in Paperless geändert,
  speichert Lector nicht. Lector zeigt dann den neuen Stand und behält die Eingaben im Formular.
- **Notizen:** In der Ansicht kann man eine Notiz hinzufügen und eine Notiz löschen.
- **Löschen:** Ein Dokument kann nach einer Rückfrage in den Papierkorb von Paperless verschoben
  werden. Lector räumt danach seine eigenen Bezüge auf: Rechnung, Empfänger-Cache und die
  Verknüpfung des Vorgangs. Derselbe Scan darf danach erneut verarbeitet werden.
- Grenze in `PRODUCT.md` und `CLAUDE.md` neu ziehen: Diese Metadaten pflegt Lector.
  Custom Fields (außer Lectors eigenen), das Umbenennen und Zusammenführen von Stammdaten,
  Regeln und Berechtigungen bleiben in Paperless. Das Zusammenführen folgt in
  `korrespondenten-zusammenfuehren`.

## Capabilities

### New Capabilities

- `metadaten-pflege`: Bearbeiten der Paperless-Metadaten, Anlegen neuer Stammdaten beim
  Bearbeiten, Notizen und das Löschen von Dokumenten aus Lector heraus.

### Modified Capabilities

- `paperless-dokumentansicht`: Die Ansicht bleibt beim Öffnen lesend, bietet aber den
  Bearbeiten-Modus an. Speichern und Löschen aus der Seitenleiste aktualisieren die Liste ohne
  Neuladen.

## Impact

- Code: `app/paperless.py` (PATCH des Dokuments, `modified` mitlesen, Stammdaten anlegen,
  Notiz löschen, Dokument löschen), `app/paperless_sync.py` (Speichern mit Konfliktprüfung,
  Namen-Cache ungültig machen, Aufräumen nach dem Löschen), `app/repository.py` und `app/db.py`
  (Vorgang als „in Paperless gelöscht“ markieren, Rechnung und Empfänger-Cache entfernen),
  `app/main.py` (Routen für Bearbeiten, Notizen, Löschen), Vorlagen der Dokumentansicht,
  `app/static/app.js` (Tag-Auswahl und Listen-Aktualisierung), `app/static/app.css`.
- Paperless: Der Zugangsschlüssel `PAPERLESS_TOKEN` braucht Schreib- und Löschrechte auf
  Dokumente und das Recht, Korrespondenten, Dokumenttypen und Tags anzulegen. Im Paperless-
  Verlauf erscheinen Änderungen unter dem Nutzer dieses Tokens.
- Doku: neue `feature-documentation/paperless-integration/metadaten-pflege.md`,
  `PRODUCT.md`, `CLAUDE.md`, `prd/PROGRESS.md`.
- Keine neue Konfiguration. App-Schnittstelle und iOS bleiben unverändert (folgt in
  `app-schnittstelle-alltag` und `ios-alltag`).
