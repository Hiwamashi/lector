## MODIFIED Requirements

### Requirement: Der Ereignisstrom ist für Clients der Schnittstelle nutzbar

Der Dienst MUSS den bestehenden Ereignisstrom für Live-Aktualisierungen auch Clients
zugänglich machen, die sich mit einem Zugangsschlüssel ausweisen. Jedes Ereignis zu einem
Vorgang MUSS als solches erkennbar sein und die Kennung des geänderten Vorgangs tragen,
damit der Client gezielt nachladen kann. Das gilt auch für einen Vorgang, der gerade erst
angelegt wurde. Ändert Lector ein Paperless-Dokument (Metadaten, Notizen, Empfänger) oder
verschiebt es in den Papierkorb, MUSS der Strom ein Ereignis tragen, das als Änderung an einem
Paperless-Dokument erkennbar ist und dessen Paperless-ID nennt. Ereignisse anderer Bereiche
darf der Strom weiterhin enthalten.

#### Scenario: Neuer Vorgang nach einem Upload

- **WHEN** ein Client den Ereignisstrom geöffnet hat und eine von ihm übergebene Datei
  aufgenommen wird
- **THEN** erhält er ein Ereignis mit der Kennung des neuen Vorgangs

#### Scenario: Ereignisstrom mit Zugangsschlüssel

- **WHEN** ein Client im Modus `oidc` den Ereignisstrom mit gültigem Zugangsschlüssel und
  ohne Cookie öffnet
- **THEN** bleibt die Verbindung offen und liefert Ereignisse

#### Scenario: Metadaten geändert

- **WHEN** ein Nutzer im Web den Titel des Paperless-Dokuments 1234 ändert
- **THEN** erhält ein verbundener Client ein Ereignis, das das Paperless-Dokument 1234 nennt
