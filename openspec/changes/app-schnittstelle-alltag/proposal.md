# Proposal

## Why

Prämisse seit 2026-12-20: Im Alltag nutzt man nur Lector. In der Weboberfläche geht das inzwischen
für Archiv, Dokumentansicht, Rechnungen, Empfänger und die Pflege der Metadaten. Die App-
Schnittstelle unter `/api/v1` kennt aber nur Vorgänge, Entscheidungen über angehaltene Vorgänge
und den Upload. Die iOS-App kann deshalb nichts davon anbieten. Dieser Change macht die
Alltagsfunktionen der Weboberfläche über die Schnittstelle nutzbar. Die App selbst folgt in
`ios-alltag`.

## What Changes

- **Funktionsauskunft:** Ein angemeldeter Endpunkt nennt, welche Bereiche der Server anbietet
  (Archiv, Rechnungen, Empfänger, KI-Vorschlag, SevDesk). Die offene Selbstauskunft `/api/info`
  bleibt unverändert und verrät weiter nichts über die Konfiguration.
- **Archiv:** Suche über alle Paperless-Dokumente mit denselben Filtern und Sortierungen wie im
  Web, seitenweise, dazu die Stammdatenlisten (Korrespondenten, Dokumenttypen, Tags).
- **Dokumentansicht:** Metadaten, Custom Fields, Notizen, Empfänger und, falls vorhanden, die
  zugehörige Rechnung eines Paperless-Dokuments. Dazu die Datei (Vorschau-PDF bzw. Bild) zum
  Anzeigen in der App und das Original eines Lector-Vorgangs.
- **Pflege:** Metadaten bearbeiten mit derselben Konfliktprüfung und Bestätigung neuer
  Stammdaten wie im Web, Notizen hinzufügen und löschen, Dokument in den Papierkorb verschieben.
- **Rechnungen:** Liste mit Filtern, Detail mit Zahldaten und dem GiroCode-Inhalt (EPC-Text),
  den die App selbst als QR-Code darstellt, Zahldaten korrigieren, „überwiesen“ setzen und
  zurücknehmen.
- **SevDesk:** Einstufung, Abgleichstand und Export-Sperren je Rechnung, Export einer Rechnung
  mit derselben Rückfrage wie im Web, offene ähnliche Belege (Belegabgleich) bestätigen oder
  verwerfen, Belegabzug aus SevDesk anstoßen und seinen Stand abfragen.
- **Empfänger:** Liste der Dokumente mit Empfänger-Stand, Empfänger setzen, KI-Vorschlag für ein
  Dokument anfordern.
- **Ereignisse:** Änderungen an Paperless-Dokumenten aus Lector (Bearbeiten, Notizen, Löschen)
  erscheinen im Ereignisstrom mit der Paperless-ID.

Nicht Teil dieses Changes (bleibt in der Weboberfläche): der Stapel-Export mehrerer Rechnungen,
das Verwerfen von Prüffällen und der KI-Stapellauf für Empfänger.

## Capabilities

### New Capabilities

- `app-schnittstelle-alltag`: Archiv, Dokumentansicht, Pflege, Rechnungen und Empfänger über die
  App-Schnittstelle.

### Modified Capabilities

- `app-schnittstelle`: Der Ereignisstrom kennzeichnet Änderungen an Paperless-Dokumenten.

## Impact

- Code: neue Router-Module unter `app/api_*.py` oder Abschnitte in `app/api.py` (Ausgabemodelle,
  Routen), Auslagerung gemeinsamer Kontextaufbauten aus `app/main.py` (Rechnungsübersicht,
  Empfängerliste), damit Web und Schnittstelle dieselbe Logik nutzen. `app/repository.py`
  (Ereignis `pl:<id>`), `app/paperless_sync.py` (Ereignis bei Pflege).
- Doku: `feature-documentation/app-schnittstelle.md` (neue Endpunkte), `prd/PROGRESS.md`.
- Keine neue Konfiguration, keine Datenbankänderung. Die iOS-App bleibt unverändert
  (folgt in `ios-alltag`); bestehende Endpunkte bleiben kompatibel.
