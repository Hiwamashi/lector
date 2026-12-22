## MODIFIED Requirements

### Requirement: Seite zum Zusammenführen von Korrespondenten

Ist das Archiv aktiv, MUSS Lector das Zusammenführen von Korrespondenten als Bereich der Seite
„Stammdaten zusammenführen“ anbieten, die aus dem Archiv erreichbar ist und dieselbe Anmeldung
verlangt wie die übrige Oberfläche. Der Bereich MUSS die Kandidatengruppen der letzten Suche zeigen,
je Eintrag mit Name und Zahl der Dokumente, und die Suche auf Knopfdruck neu starten lassen. Die
bisherige Adresse der Seite MUSS auf diesen Bereich weiterleiten. Ist keine Paperless-Anbindung
konfiguriert, DARF die Seite NICHT erreichbar sein.

#### Scenario: Aufruf aus dem Archiv

- **WHEN** der angemeldete Nutzer im Archiv „Stammdaten zusammenführen“ wählt
- **THEN** zeigt Lector den Bereich Korrespondenten mit den Kandidatengruppen der letzten Suche,
  Namen und Dokumentzahlen

#### Scenario: Alte Adresse

- **WHEN** jemand die bisherige Adresse „Korrespondenten zusammenführen“ aufruft
- **THEN** leitet Lector auf den Bereich Korrespondenten der Stammdaten-Seite weiter

#### Scenario: Archiv nicht aktiv

- **WHEN** keine Paperless-Anbindung konfiguriert ist und jemand die Seite direkt aufruft
- **THEN** antwortet Lector wie bei anderen Archivseiten ohne Anbindung und zeigt keine Kandidaten
