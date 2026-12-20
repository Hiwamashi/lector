## MODIFIED Requirements

### Requirement: Die App meldet sich wie die Weboberfläche an

Im Modus `oidc` MUSS die App die Anmeldung über die Plattform in einem Anmeldefenster des
Systems anbieten, wie in `plattform-anmeldung` geregelt. Sie DARF dabei weder Anmeldedaten
abfragen noch Plattform-Schlüssel erhalten. Bricht die Person ab, MUSS die App ohne Fehlermeldung
zur Anmeldung zurückkehren. Eine Anmeldung mit Nutzername und Passwort DARF die App in keinem Modus
anbieten. Den erhaltenen Zugangsschlüssel MUSS die App ausschließlich im
geschützten Schlüsselspeicher des Geräts aufbewahren, sodass nur die App und ihre
Teilen-Erweiterung ihn lesen können. Im
Modus `none` DARF die App keine Anmeldung verlangen.

#### Scenario: Anmeldung mit MFA

- **WHEN** das Konto der Person bei der Plattform einen zweiten Faktor verlangt
- **THEN** fragt die Plattform ihn im Anmeldefenster ab, und die App ist danach angemeldet, ohne
  selbst einen MFA-Code abgefragt zu haben

#### Scenario: MFA-Code vergessen

- **WHEN** die App im Modus `oidc` die Anmeldung zeigt
- **THEN** enthält sie weder Felder für Nutzername und Passwort noch für einen MFA-Code, sondern
  nur den Weg über die Plattform

#### Scenario: Paperless nicht erreichbar

- **WHEN** Paperless nicht erreichbar ist und sich eine Person in der App anmeldet
- **THEN** gelingt die Anmeldung über die Plattform trotzdem

#### Scenario: Anmeldung über die Plattform

- **WHEN** die App im Modus `oidc` die Anmeldung startet und sich die Person im Anmeldefenster
  bei der Plattform anmeldet
- **THEN** ist die App angemeldet und zeigt die Historie, ohne dass sie ein Passwort gesehen hat

#### Scenario: Anmeldefenster abgebrochen

- **WHEN** die Person das Anmeldefenster schließt, ohne sich anzumelden
- **THEN** zeigt die App wieder die Anmeldung, ohne einen Fehler zu melden

#### Scenario: Teilen nach Anmeldung über die Plattform

- **WHEN** die App über die Plattform angemeldet ist und ein Dokument über das Teilen-Menü
  übergeben wird
- **THEN** übergibt die Teilen-Erweiterung es mit dem gespeicherten Zugangsschlüssel
