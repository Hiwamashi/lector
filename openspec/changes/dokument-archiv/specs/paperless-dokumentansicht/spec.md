## MODIFIED Requirements

### Requirement: Die Ansicht öffnet sich aus jeder Liste als Seitenleiste

Die Listen Eingang (bisher „Dokumente“), Archiv, Rechnungen und Empfänger MÜSSEN die Ansicht eines Eintrags als
Seitenleiste neben der Liste öffnen, ohne die Seite zu wechseln. Das geöffnete Dokument
MUSS in der Adresse der Seite stehen, sodass Neuladen, Zurück-Taste und ein geteilter Link
denselben Zustand wiederherstellen. Filter, Sortierung und Scrollposition der Liste MÜSSEN
beim Öffnen, Wechseln und Schließen erhalten bleiben. Die geöffnete Zeile MUSS in der Liste
markiert sein. Ohne ausgeführtes JavaScript MUSS ein Klick auf den Eintrag die Ansicht als
eigene Seite öffnen.

#### Scenario: Aus der Rechnungsliste öffnen

- **WHEN** der Nutzer in der gefilterten Rechnungsliste einen Titel anklickt
- **THEN** öffnet sich die Ansicht als Seitenleiste, die Liste bleibt mit Filter sichtbar und
  die Adresse enthält das geöffnete Dokument

#### Scenario: Neu laden

- **WHEN** der Nutzer die Seite mit geöffneter Seitenleiste neu lädt
- **THEN** ist dieselbe Liste mit demselben Filter und derselben geöffneten Seitenleiste zu
  sehen

#### Scenario: Zurück-Taste

- **WHEN** der Nutzer nacheinander zwei Dokumente öffnet und dann zurück navigiert
- **THEN** zeigt die Seitenleiste wieder das erste Dokument

#### Scenario: Ohne JavaScript

- **WHEN** JavaScript nicht ausgeführt wird und der Nutzer einen Eintrag anklickt
- **THEN** öffnet sich die Ansicht als eigene Seite

#### Scenario: Aus dem Archiv öffnen

- **WHEN** der Nutzer im gefilterten Archiv einen Eintrag anklickt
- **THEN** öffnet sich die Ansicht als Seitenleiste, Suche und Filter des Archivs bleiben erhalten,
  und die Adresse enthält das geöffnete Dokument

