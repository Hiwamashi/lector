# Spec Delta

## MODIFIED Requirements

### Requirement: Die Serveradresse wird bei der Einrichtung eingegeben und gespeichert

Die App MUSS beim ersten Start nach der Adresse des Lector-Dienstes fragen. Bevor sie die
Adresse übernimmt, MUSS sie prüfen, ob dort ein Lector mit einer unterstützten Version der
Schnittstelle antwortet, und den Zugangsmodus ermitteln. Nennt der Dienst einen Zugangsmodus,
den die App nicht kennt, MUSS sie dazu auffordern, die App zu aktualisieren, statt die Adresse
als ungültig abzulehnen. Eine bestätigte Adresse MUSS die App
dauerhaft speichern, damit sie nach einem Neustart nicht erneut abgefragt wird. Bei einer
späteren Einrichtung MUSS die zuletzt bestätigte Adresse vorausgefüllt sein. Eine Adresse
ohne verschlüsselte Verbindung MUSS die App ablehnen, außer sie verweist ins lokale Netz.

#### Scenario: Gültige Adresse

- **WHEN** eine Person die Adresse eines erreichbaren Lector-Dienstes eingibt
- **THEN** übernimmt die App die Adresse und fährt mit der Anmeldung fort, im Modus `none`
  direkt mit der Historie

#### Scenario: Adresse ohne Lector

- **WHEN** unter der eingegebenen Adresse kein Lector antwortet
- **THEN** speichert die App die Adresse nicht und meldet, dass dort kein Lector gefunden wurde

#### Scenario: Unverschlüsselte öffentliche Adresse

- **WHEN** eine Adresse mit `http://` außerhalb des lokalen Netzes eingegeben wird
- **THEN** lehnt die App sie mit Hinweis auf die fehlende Verschlüsselung ab

#### Scenario: Neustart der App

- **WHEN** die App nach erfolgreicher Einrichtung beendet und neu gestartet wird
- **THEN** verwendet sie die gespeicherte Adresse, ohne erneut danach zu fragen

#### Scenario: Unbekannter Zugangsmodus

- **WHEN** die Selbstauskunft einen Zugangsmodus nennt, den die App nicht kennt
- **THEN** fordert die App dazu auf, sie zu aktualisieren, und meldet nicht „Kein Lector gefunden“

### Requirement: Die App meldet sich wie die Weboberfläche an

Im Modus `oidc` MUSS die App die Anmeldung über die Plattform in einem Anmeldefenster des
Systems anbieten, wie in `plattform-anmeldung` geregelt. Sie DARF dabei weder Anmeldedaten
abfragen noch Plattform-Schlüssel erhalten. Bricht die Person ab, MUSS die App ohne Fehlermeldung
zur Anmeldung zurückkehren. Im Modus `paperless` MUSS die App eine Anmeldung mit Nutzername,
Passwort und einem optionalen MFA-Code anbieten. Sie MUSS die vier Ablehnungsgründe des Dienstes unterscheidbar
anzeigen: Anmeldung fehlgeschlagen, MFA-Code erforderlich, Paperless nicht erreichbar und
vorübergehend gebremst. Den erhaltenen Zugangsschlüssel MUSS die App ausschließlich im
geschützten Schlüsselspeicher des Geräts aufbewahren, sodass nur die App und ihre
Teilen-Erweiterung ihn lesen können. Passwort und MFA-Code DARF die App NICHT speichern. Im
Modus `none` DARF die App keine Anmeldung verlangen.

#### Scenario: Anmeldung mit MFA

- **WHEN** eine Person Nutzername, Passwort und gültigen MFA-Code eines Paperless-Kontos
  eingibt
- **THEN** ist die App angemeldet und zeigt die Historie

#### Scenario: MFA-Code vergessen

- **WHEN** die Anmeldung ohne MFA-Code mit dem Grund „MFA-Code erforderlich“ abgelehnt wird
- **THEN** fordert die App ausdrücklich zur Eingabe des MFA-Codes auf, und Nutzername und
  Passwort bleiben eingetragen

#### Scenario: Paperless nicht erreichbar

- **WHEN** die Anmeldung mit dem Grund „Paperless nicht erreichbar“ abgelehnt wird
- **THEN** meldet die App diesen Grund und nicht falsche Anmeldedaten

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
