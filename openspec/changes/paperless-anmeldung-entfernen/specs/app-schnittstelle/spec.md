## MODIFIED Requirements

### Requirement: Der Dienst gibt ohne Anmeldung Auskunft über sich

Der Dienst MUSS unter einem festen Pfad der Schnittstelle ohne Anmeldung eine Selbstauskunft
liefern. Sie MUSS erkennen lassen, dass es sich um Lector handelt, und die Version der
Schnittstelle sowie den geltenden Zugangsmodus (`none` oder `oidc`) nennen. Darüber
hinaus DARF die Selbstauskunft keine Angaben zum Betrieb, zu Vorgängen, zur Konfiguration oder
zu angebundenen Diensten enthalten.

#### Scenario: Selbstauskunft im Modus `paperless`

- **WHEN** die Selbstauskunft abgefragt wird
- **THEN** nennt sie nie den Zugangsmodus `paperless`, weil der Dienst in diesem Modus nicht
  mehr startet

#### Scenario: Selbstauskunft im Modus `none`

- **WHEN** die Selbstauskunft im Modus `none` abgefragt wird
- **THEN** nennt sie den Zugangsmodus `none`

#### Scenario: Keine Betriebsangaben

- **WHEN** die Selbstauskunft abgefragt wird
- **THEN** enthält die Antwort weder Vorgänge oder Zähler noch Konfigurationswerte oder die
  Adresse von Paperless

#### Scenario: Selbstauskunft im Modus `oidc`

- **WHEN** die Selbstauskunft im Modus `oidc` ohne Anmeldung abgefragt wird
- **THEN** nennt sie den Zugangsmodus `oidc` und weder Aussteller noch Client-Kennung der
  Plattform-Anmeldung

### Requirement: Die Schnittstelle antwortet maschinenlesbar und leitet nie um

Jede Antwort der Schnittstelle MUSS maschinenlesbar strukturiert sein, auch im Fehlerfall.
Ein Fehler MUSS einen festen, maschinenlesbaren Fehlercode und eine lesbare Meldung tragen.
Die Schnittstelle DARF NICHT auf Seiten der Weboberfläche umleiten. Eine Anfrage ohne gültige
Sitzung MUSS im Anmeldemodus mit dem Status „nicht angemeldet“ (401) beantwortet werden.

#### Scenario: Anfrage ohne Sitzung

- **WHEN** im Anmeldemodus die Vorgangsliste der Schnittstelle ohne gültige Sitzung
  abgefragt wird
- **THEN** antwortet der Dienst mit 401 und einem Fehlercode statt mit einer Umleitung zur
  Anmeldeseite

#### Scenario: Unbekannter Vorgang

- **WHEN** das Detail eines nicht vorhandenen Vorgangs abgefragt wird
- **THEN** antwortet der Dienst mit „nicht gefunden“ (404) und einem Fehlercode

#### Scenario: Passwort-Anmeldung im Modus `oidc`

- **WHEN** eine Anmeldung mit Nutzername und Passwort über die Schnittstelle versucht wird
- **THEN** gibt der Dienst keinen Zugangsschlüssel aus: ohne Sitzung antwortet er wie bei jedem
  geschützten Bereich mit 401, mit Sitzung oder im Modus `none` mit „nicht gefunden“ (404)

### Requirement: Der Ereignisstrom ist für Clients der Schnittstelle nutzbar

Der Dienst MUSS den bestehenden Ereignisstrom für Live-Aktualisierungen auch Clients
zugänglich machen, die sich mit einem Zugangsschlüssel ausweisen. Jedes Ereignis zu einem
Vorgang MUSS als solches erkennbar sein und die Kennung des geänderten Vorgangs tragen,
damit der Client gezielt nachladen kann. Das gilt auch für einen Vorgang, der gerade erst
angelegt wurde. Ereignisse anderer Bereiche darf der Strom weiterhin enthalten.

#### Scenario: Neuer Vorgang nach einem Upload

- **WHEN** ein Client den Ereignisstrom geöffnet hat und eine von ihm übergebene Datei
  aufgenommen wird
- **THEN** erhält er ein Ereignis mit der Kennung des neuen Vorgangs

#### Scenario: Ereignisstrom mit Zugangsschlüssel

- **WHEN** ein Client im Modus `oidc` den Ereignisstrom mit gültigem Zugangsschlüssel und
  ohne Cookie öffnet
- **THEN** bleibt die Verbindung offen und liefert Ereignisse
