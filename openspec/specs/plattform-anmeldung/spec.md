# plattform-anmeldung Specification

## Purpose
Regelt, wie sich Personen im Zugangsmodus `oidc` über die Plattform-Anmeldung (OpenID Connect)
bei Lector anmelden und abmelden, im Browser wie in der App, und wie sich der Dienst bei Abbruch
oder Ausfall der Plattform verhält.

## Requirements

### Requirement: Die Anmeldung im Browser läuft über die Plattform

Im Modus `oidc` MUSS die Anmeldeseite die Person zur Plattform-Anmeldung weiterleiten, statt
Nutzername und Passwort selbst abzufragen. Nach der Rückkehr MUSS der Dienst die
Anmeldebestätigung der Plattform prüfen und bei Erfolg eine eigene Sitzung eröffnen. Danach MUSS
die Person auf der ursprünglich aufgerufenen Seite landen, ersatzweise auf der Startseite.
Bereits angemeldete Personen MÜSSEN von der Anmeldeseite zur Startseite weitergeleitet werden.

#### Scenario: Erfolgreiche Anmeldung

- **WHEN** eine nicht angemeldete Person eine Seite aufruft und sich bei der Plattform anmeldet
- **THEN** ist sie bei Lector angemeldet und sieht die ursprünglich aufgerufene Seite

#### Scenario: Bestehende Plattform-Sitzung

- **WHEN** eine Person bereits bei der Plattform angemeldet ist und Lector ohne Sitzung aufruft
- **THEN** wird sie ohne erneute Eingabe von Anmeldedaten angemeldet

#### Scenario: Bereits angemeldet

- **WHEN** eine bei Lector angemeldete Person die Anmeldeseite aufruft
- **THEN** wird sie zur Startseite weitergeleitet, ohne die Plattform zu befragen

### Requirement: Die Rückkehr von der Plattform wird vollständig geprüft

Der Dienst DARF eine Rückkehr von der Plattform nur annehmen, wenn sie zu einer Anmeldung gehört,
die er selbst begonnen hat und die höchstens zehn Minuten zurückliegt. Die Anmeldebestätigung MUSS
von der konfigurierten Plattform stammen, für Lector ausgestellt, gültig und unverändert sein.
Jede begonnene Anmeldung DARF nur einmal abgeschlossen werden. Scheitert eine dieser Prüfungen,
MUSS die Person abgemeldet bleiben und einen Hinweis mit der Möglichkeit zum Neuversuch erhalten.

#### Scenario: Rückkehr ohne begonnene Anmeldung

- **WHEN** die Rückkehradresse mit einem Code aufgerufen wird, ohne dass dieser Browser eine
  Anmeldung begonnen hat
- **THEN** entsteht keine Sitzung, und die Seite bietet einen Neuversuch an

#### Scenario: Veränderte Anmeldebestätigung

- **WHEN** die Anmeldebestätigung eine ungültige Signatur, einen fremden Aussteller oder einen
  anderen Empfänger als Lector trägt
- **THEN** entsteht keine Sitzung

#### Scenario: Wiederholte Rückkehr

- **WHEN** dieselbe Rückkehr ein zweites Mal aufgerufen wird
- **THEN** entsteht keine weitere Sitzung

### Requirement: Den Zugang entscheidet die Plattform

Im Modus `oidc` MUSS der Dienst jede Person zulassen, deren Anmeldung die Plattform für Lector
bestätigt. Eine eigene Prüfung von Rollen, Gruppen oder Rechten DARF er nicht vornehmen. Lehnt
die Plattform den Zugang ab oder bricht die Person ab, MUSS der Dienst dies als eigenen Grund
anzeigen und DARF keine Sitzung eröffnen. Als angezeigter Name MUSS der Nutzername dienen, den
die Plattform übermittelt.

#### Scenario: Plattform verweigert den Zugang

- **WHEN** die Plattform die Anmeldung einer Person ohne Zugang zu Lector ablehnt und mit einem
  Fehler zurückleitet
- **THEN** bleibt die Person abgemeldet, und die Seite meldet, dass die Anmeldung abgelehnt oder
  abgebrochen wurde

#### Scenario: Name in der Oberfläche

- **WHEN** eine Person angemeldet ist
- **THEN** zeigt die Oberfläche den Nutzernamen aus der Plattform an

### Requirement: Der Dienst bewahrt keine Plattform-Schlüssel auf

Der Dienst DARF von der Plattform ausgestellte Zugangs-, Erneuerungs- oder Identitätsschlüssel
weder speichern noch für andere Zwecke verwenden und DARF sie in keinem Protokoll ausgeben. Die
Bestätigung der Plattform dient ausschließlich dazu, eine eigene Sitzung zu eröffnen. Das
Client-Geheimnis von Lector DARF in keiner Antwort und keinem Protokoll erscheinen.

#### Scenario: Protokoll einer Anmeldung

- **WHEN** eine Anmeldung über die Plattform gelingt oder scheitert
- **THEN** enthält das Protokoll Zeitpunkt, Absenderadresse, Ergebnis und gegebenenfalls den
  Nutzernamen, aber keinen Schlüssel, keinen Code und kein Client-Geheimnis

### Requirement: Ist die Plattform nicht erreichbar, schlägt nur die neue Anmeldung fehl

Kann der Dienst die Plattform beim Beginn oder Abschluss einer Anmeldung nicht erreichen oder
antwortet sie mit einem Serverfehler, MUSS er dies als eigenen Grund anzeigen, unterscheidbar von
einer abgelehnten Anmeldung. Einen Zugangsweg, der ohne Plattform auskommt, DARF er im Modus
`oidc` NICHT anbieten. Bestehende Sitzungen MÜSSEN gültig bleiben, und der Dienst MUSS auch ohne
erreichbare Plattform starten.

#### Scenario: Plattform beim Anmelden nicht erreichbar

- **WHEN** eine Person sich anmelden will und die Plattform nicht antwortet
- **THEN** bleibt sie abgemeldet, und die Seite meldet, dass die Plattform-Anmeldung nicht
  erreichbar ist

#### Scenario: Angemeldete Person während eines Plattform-Ausfalls

- **WHEN** eine angemeldete Person die Oberfläche nutzt, während die Plattform nicht erreichbar ist
- **THEN** bleibt sie angemeldet und kann weiterarbeiten

#### Scenario: Start ohne Plattform

- **WHEN** der Dienst im Modus `oidc` startet, während die Plattform nicht erreichbar ist
- **THEN** startet er und meldet sich gesund

### Requirement: Die Anmeldung im Browser läuft über die öffentliche Adresse

Im Modus `oidc` MUSS der Dienst eine Anmeldung im Browser stets unter der konfigurierten
öffentlichen Adresse (`LECTOR_PUBLIC_URL`) beginnen. Wird die Anmeldeseite unter einer anderen
Adresse aufgerufen (z. B. über die Adresse im lokalen Netz), MUSS er zuerst zur Anmeldeseite unter
der öffentlichen Adresse weiterleiten und dabei das Rücksprungziel erhalten.

#### Scenario: Aufruf über die Adresse im lokalen Netz

- **WHEN** die Anmeldeseite über `http://10.51.25.51:8001/login` aufgerufen wird
- **THEN** leitet der Dienst zur Anmeldeseite unter der öffentlichen Adresse weiter

### Requirement: Eine App meldet sich über eine vom Dienst vermittelte Plattform-Anmeldung an

Im Modus `oidc` MUSS der Dienst einer App eine Anmeldung anbieten, die im Anmeldefenster des
Systems über die Plattform läuft. Die App DARF dabei nie Plattform-Schlüssel erhalten. Stattdessen
MUSS der Dienst nach erfolgreicher Anmeldung die feste Rückkehradresse der App mit einem
Einmalcode aufrufen. Gegen diesen Code und den Nachweis, dass sie die Anmeldung selbst begonnen
hat, MUSS die App einen Zugangsschlüssel erhalten. Für ihn gelten die Regeln aus `web-zugang`.

#### Scenario: Erfolgreiche Anmeldung der App

- **WHEN** eine App die Anmeldung beginnt, die Person sich bei der Plattform anmeldet und die App
  den Einmalcode mit ihrem Nachweis einlöst
- **THEN** erhält sie einen Zugangsschlüssel und den Nutzernamen, und der Dienst führt dafür eine
  Sitzung

#### Scenario: App über die Adresse im lokalen Netz eingerichtet

- **WHEN** die App mit der Adresse im lokalen Netz eingerichtet ist und die Anmeldung dort beginnt
- **THEN** gelingt die Anmeldung, und der Zugangsschlüssel gilt für Anfragen an diese Adresse

#### Scenario: Rückkehr an ein anderes Ziel

- **WHEN** der Beginn der App-Anmeldung eine andere Rückkehradresse als die feste der App verlangt
- **THEN** lehnt der Dienst ab und leitet nicht dorthin weiter

### Requirement: Der Einmalcode ist kurzlebig und an die beginnende App gebunden

Ein Einmalcode MUSS nach zwei Minuten verfallen und DARF nur einmal eingelöst werden. Ohne den
passenden Nachweis der App, die die Anmeldung begonnen hat, DARF er keinen Zugangsschlüssel
liefern. Ein Fehlschlag MUSS maschinenlesbar beantwortet werden und DARF nicht erkennen lassen,
welche Angabe falsch war. Im Modus `none` und im Modus `paperless` DARF es diese Anmeldung
nicht geben.

#### Scenario: Abgefangener Code ohne Nachweis

- **WHEN** jemand einen Einmalcode ohne den passenden Nachweis einlösen will
- **THEN** erhält er keinen Zugangsschlüssel, und die Antwort nennt den Grund „Anmeldung
  fehlgeschlagen“

#### Scenario: Code zweimal eingelöst

- **WHEN** ein bereits eingelöster Einmalcode erneut eingelöst wird
- **THEN** erhält der Client keinen weiteren Zugangsschlüssel

#### Scenario: Abgelaufener Code

- **WHEN** ein Einmalcode später als zwei Minuten nach seiner Ausgabe eingelöst wird
- **THEN** erhält der Client keinen Zugangsschlüssel

#### Scenario: Anmeldung über die App in einem anderen Modus

- **WHEN** im Modus `paperless` oder `none` der Beginn oder die Einlösung dieser Anmeldung
  angefragt wird
- **THEN** antwortet der Dienst mit „nicht gefunden“ (404)

### Requirement: Abmelden führt zur Abmeldeseite der Plattform

Im Modus `oidc` MUSS das Abmelden in der Weboberfläche die Sitzung beim Dienst beenden, wie in
`web-zugang` geregelt, und die Person anschließend zur Abmeldeseite der Plattform weiterleiten,
damit sie dort auch die Plattform-Sitzung beenden kann. Ist die Plattform nicht erreichbar, MUSS
der Dienst stattdessen eine eigene Seite zeigen, die das Abmelden bei Lector bestätigt. Das
Abmelden einer App beendet nur deren Sitzung beim Dienst.

#### Scenario: Abmelden im Browser

- **WHEN** eine angemeldete Person sich in der Weboberfläche abmeldet
- **THEN** ist ihre Sitzung beim Dienst ungültig, und sie landet auf der Abmeldeseite der
  Plattform

#### Scenario: Abmelden ohne erreichbare Plattform

- **WHEN** eine Person sich abmeldet, während die Plattform nicht erreichbar ist
- **THEN** ist ihre Sitzung beim Dienst ungültig, und eine Seite von Lector bestätigt die Abmeldung
