## ADDED Requirements

### Requirement: Der Beleg trägt den Dateinamen des Paperless-Originals

Beim Export MUSS der an SevDesk hochgeladene Beleg den Dateinamen des Originals tragen, den
Paperless beim Herunterladen nennt. Nennt Paperless den Namen in kodierter Form (`filename*`),
MUSS diese Form Vorrang haben, damit Umlaute und Leerzeichen erhalten bleiben. Nennt Paperless
keinen Namen, MUSS ein Ersatzname aus der Kennung des Dokuments gelten.

#### Scenario: Paperless nennt beide Formen

- **WHEN** Paperless das Original mit `filename="Rechnung Grünwald.pdf"` und
  `filename*=utf-8''Rechnung%20Gr%C3%BCnwald.pdf` ausliefert
- **THEN** heißt der Beleg in SevDesk „Rechnung Grünwald.pdf“, ohne Reste des zweiten Parameters

#### Scenario: Paperless nennt keinen Namen

- **WHEN** die Antwort von Paperless keinen Dateinamen enthält
- **THEN** trägt der Beleg einen Ersatznamen aus der Kennung des Dokuments, und der Export läuft
  weiter
