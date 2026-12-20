# Spec Delta

## MODIFIED Requirements

### Requirement: Der Dienst gibt ohne Anmeldung Auskunft über sich

Der Dienst MUSS unter einem festen Pfad der Schnittstelle ohne Anmeldung eine Selbstauskunft
liefern. Sie MUSS erkennen lassen, dass es sich um Lector handelt, und die Version der
Schnittstelle sowie den geltenden Zugangsmodus (`none`, `oidc` oder `paperless`) nennen. Darüber
hinaus DARF die Selbstauskunft keine Angaben zum Betrieb, zu Vorgängen, zur Konfiguration oder
zu angebundenen Diensten enthalten.

#### Scenario: Selbstauskunft im Modus `paperless`

- **WHEN** die Selbstauskunft im Modus `paperless` ohne Anmeldung abgefragt wird
- **THEN** antwortet der Dienst erfolgreich mit der Kennung von Lector, der Version der
  Schnittstelle und dem Zugangsmodus `paperless`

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
Sitzung MUSS in jedem Anmeldemodus mit dem Status „nicht angemeldet“ (401) beantwortet werden.

#### Scenario: Anfrage ohne Sitzung

- **WHEN** in einem Anmeldemodus die Vorgangsliste der Schnittstelle ohne gültige Sitzung
  abgefragt wird
- **THEN** antwortet der Dienst mit 401 und einem Fehlercode statt mit einer Umleitung zur
  Anmeldeseite

#### Scenario: Unbekannter Vorgang

- **WHEN** das Detail eines nicht vorhandenen Vorgangs abgefragt wird
- **THEN** antwortet der Dienst mit „nicht gefunden“ (404) und einem Fehlercode

#### Scenario: Passwort-Anmeldung im Modus `oidc`

- **WHEN** im Modus `oidc` die Anmeldung mit Nutzername und Passwort über die Schnittstelle
  versucht wird
- **THEN** antwortet der Dienst mit „nicht gefunden“ (404) und einem Fehlercode
