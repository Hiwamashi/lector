# Proposal

## Why

Im Alltag pflegt man Metadaten nur noch in Lector. Paperless enthält 282 Korrespondenten, darunter
Dubletten in unterschiedlicher Schreibweise („Telekom“, „Telekom Deutschland GmbH“). Dokumente eines
Absenders liegen dadurch unter mehreren Namen, Archiv-Filter und die Kontext-Historie der Rechnungen
zerfallen. Ein einfacher Namensvergleich findet im Bestand nur eine von vielen Dubletten. Das
Zusammenführen gibt es bisher nur in Paperless, und auch dort nur von Hand pro Dokument. Mit
`metadaten-pflege` wurde es als eigener Schritt angekündigt.

## What Changes

- **Neue Seite „Korrespondenten zusammenführen“** im Web, erreichbar aus dem Archiv. Sie zeigt
  Gruppen von Korrespondenten, die vermutlich denselben Absender meinen, mit Dokumentzahl je
  Eintrag.
- **Kandidaten:** Lector sucht Kandidaten auf Knopfdruck. Ein Namensvergleich findet ähnliche
  Schreibweisen (ohne Rechtsform, Satzzeichen, Groß- und Kleinschreibung). Ist die KI-Bewertung
  eingerichtet, prüft Claude zusätzlich die ganze Namensliste und bewertet jede Gruppe: dieselbe
  Firma, verschieden oder unsicher, mit Begründung und einem Vorschlag, welcher Name bleibt.
- **Bestätigung:** Zusammengeführt wird nur nach Rückfrage. Der Nutzer wählt den Namen, der bleibt.
  Die Rückfrage nennt die Zahl der umzuhängenden Dokumente und weist auf Zuordnungsregeln der
  wegfallenden Einträge hin.
- **Zusammenführen:** Lector hängt alle Dokumente der wegfallenden Einträge auf den bleibenden
  Korrespondenten um und löscht die wegfallenden Einträge in Paperless. Lectors eigene Rechnungsdaten
  übernehmen den neuen Namen sofort.
- **Rückgängig:** Jede Zusammenführung wird protokolliert. Rückgängig legt die gelöschten Einträge
  mit ihren Einstellungen neu an und hängt die damals umgehängten Dokumente zurück, sofern sie noch
  beim bleibenden Korrespondenten liegen.
- **„Kein Duplikat“:** Abgelehnte Gruppen merkt sich Lector und schlägt sie nicht erneut vor.
- **Grenze verschiebt sich:** `metadaten-pflege` schließt das Zusammenführen bisher aus. Künftig ist
  das Zusammenführen von Korrespondenten erlaubt; Umbenennen und Löschen von Stammdaten sowie das
  Zusammenführen von Tags und Dokumenttypen bleiben in Paperless.

Nicht Teil dieses Changes: Tags und Dokumenttypen zusammenführen (späterer Schritt), freies
Umbenennen, Anpassen von Paperless-Regeln, Workflows und Mail-Regeln, die App-Schnittstelle und die
iOS-App, eine automatische Zusammenführung ohne Rückfrage.

## Capabilities

### New Capabilities

- `korrespondenten-zusammenfuehren`: Kandidatensuche (Namensvergleich und KI-Bewertung),
  Zusammenführen nach Bestätigung, Protokoll und Rückgängig, Merkliste abgelehnter Gruppen.

### Modified Capabilities

- `metadaten-pflege`: Die Anforderung „Neue Stammdaten beim Bearbeiten anlegen“ schließt das
  Zusammenführen nicht mehr pauschal aus, sondern verweist für Korrespondenten auf die neue Fähigkeit.

## Impact

- **Code:** `app/paperless.py` (Korrespondenten mit Zählern und Einstellungen lesen, Dokumente per
  Sammeländerung umhängen, Korrespondenten anlegen mit Einstellungen und löschen), neues Modul für
  Kandidaten und Zusammenführung, KI-Bewerter nach dem Muster von `app/recipient_llm.py`, Routen
  und Templates im Web, `app/db.py` (Tabellen für Protokoll und abgelehnte Gruppen),
  `app/repository.py` (Rechnungsnamen nachziehen), Namenscache in `app/paperless_sync.py`.
- **Konfiguration:** neuer Schalter für die KI-Bewertung, nutzt den vorhandenen
  `ANTHROPIC_API_KEY` und ist ohne Angabe an, sobald der Schlüssel gesetzt ist.
- **Externe Dienste:** Die KI-Bewertung schickt die Korrespondenten-Namen und Dokumentzahlen an die
  Anthropic-API. Ohne Schlüssel oder mit `FEATURE_CORRESPONDENT_LLM=false` läuft nur der lokale Namensvergleich.
- **Paperless:** Lectors Token braucht Rechte zum Ändern von Dokumenten sowie zum Anlegen und Löschen
  von Korrespondenten. Gelöschte Korrespondenten fallen in Paperless aus Regeln, Workflows und
  gespeicherten Ansichten heraus.
- **Doku:** `PRODUCT.md`, `CLAUDE.md`, `feature-documentation/`, `prd/PROGRESS.md`.
