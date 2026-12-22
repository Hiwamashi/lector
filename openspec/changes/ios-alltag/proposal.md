# Proposal

## Why

Im Alltag nutzt man nur noch Lector, Paperless ist das Backend. Die iOS-App kann bisher aber nur
Belege übergeben und die Verarbeitung verfolgen. Archiv, Dokumentansicht, Pflege der Metadaten,
Rechnungen mit GiroCode und „überwiesen“, Empfänger sowie SevDesk-Export und Belegabgleich gibt es
nur im Web. Seit `app-schnittstelle-alltag` liefert die Schnittstelle all das. Jetzt kann die App
es nutzen, damit man unterwegs nicht in den Browser wechseln muss.

## What Changes

- **Bereiche in der App:** Unten gibt es Reiter für Eingang (die bisherige Historie), Archiv,
  Rechnungen und Empfänger. Die App fragt `GET /api/v1/features` ab und zeigt nur Bereiche, die
  der Dienst anbietet.
- **Archiv:** Suche, Filter nach Korrespondent, Dokumenttyp, Tags und Zeitraum, Sortierung und
  Nachladen beim Blättern.
- **Dokumentansicht:** Metadaten, Tags, Zusatzfelder, Notizen, Vorschau der Datei im
  PDF-Betrachter mit Teilen-Menü, Sprung zur Rechnung und zum Lector-Vorgang.
- **Pflege:** Bearbeiten von Titel, Datum, Korrespondent, Dokumenttyp, Tags und Archivnummer.
  Neue Stammdaten werden erst nach Rückfrage angelegt. Bei einem Konflikt zeigt die App den neuen
  Stand und behält die eigenen Änderungen. Notizen lassen sich anlegen und löschen, ein Dokument
  nach Rückfrage löschen.
- **Rechnungen:** Liste mit Suche, Filter „offen“, Sortierung und Blättern. Im Detail erzeugt
  die App den GiroCode aus dem EPC-Text und zeigt die Zahldaten zum Kopieren. Zahldaten lassen sich
  korrigieren, „überwiesen“ setzen und zurücknehmen.
- **SevDesk:** Export mit Rückfrage bei Rückfragegründen, Anzeige von Sperren und Einstufung.
  Ähnliche Belege lassen sich bestätigen oder verwerfen, der Belegabzug anzeigen und neu abrufen.
- **Empfänger:** Liste mit Suche und Filter „ohne Empfänger“. Den Empfänger wählt man aus den
  Optionen aus Paperless. Den KI-Vorschlag kann man anfordern und übernehmen.
- **Eingang:** Das Detail eines Vorgangs führt zur Dokumentansicht, wenn der Vorgang mit einem
  Paperless-Dokument verknüpft ist, und sonst zum lokalen Original.
- **Live:** Die App wertet zusätzlich die Ereignisse `pl:`, `inv:` und `rec:` aus und
  aktualisiert offene Ansichten.
- **Schnittstelle, ergänzend und kompatibel:**
  - Die Rechnungsliste lässt sich blättern (`limit`, `offset`). Bisher sah die App mit
    „offen“ nur die neuesten 200 Rechnungen.
  - Ein Vorgang nennt seine Paperless-Kennung und den Stand der Verknüpfung.

## Capabilities

### New Capabilities

- `ios-alltag`: Die Alltagsbereiche der iOS-App: Bereichsnavigation, Archiv, Dokumentansicht
  und Pflege, Rechnungen mit GiroCode, SevDesk-Export und Belegabgleich, Empfänger. Dazu der
  Sprung vom Vorgang zum Dokument und die Live-Aktualisierung dieser Ansichten.

### Modified Capabilities

- `app-schnittstelle-alltag`: neue Anforderungen. Die Rechnungsliste wird blätterbar, und ein
  Vorgang nennt seinen Paperless-Bezug. Bestehende Anforderungen bleiben unverändert.

## Impact

- **iOS (`ios/`):**
  - Neue Ordner unter `Lector/UI/`: `Archiv`, `Dokument`, `Rechnungen`, `Empfaenger`.
  - Neue DTOs und Aufrufe in `Shared/Network`.
  - `HauptAnsicht` wird zur Reiteransicht.
  - `EreignisStrom` liest weitere Präfixe.
  - Neue Unit- und UI-Tests.
  - Build-Nummer für TestFlight erhöhen.
- **Server:**
  - `app/api_invoices.py` bekommt die Parameter `limit` und `offset`.
  - `app/invoice_overview.py` reicht `offset` durch.
  - `app/api.py` ergänzt `DocumentOut` um `paperless_id` und `paperless_link`.
  - Tests dazu.
  - Keine Schemaänderung und keine neuen Abhängigkeiten.
- **Doku:**
  - `feature-documentation/ios-app/` bekommt neue Seiten je Bereich.
  - `feature-documentation/app-schnittstelle.md` (Blättern, Vorgangsfelder).
  - `prd/PROGRESS.md`, `ios/README.md`.
- **Nicht enthalten:**
  - Sammelaktionen des Webs (KI-Vorschläge im Stapel, Sammelexport).
  - Korrespondenten zusammenführen (`korrespondenten-zusammenfuehren`).
  - Zwischenspeicher für den Betrieb ohne Netz.
  - iPad-eigene Layouts.
