## MODIFIED Requirements

### Requirement: Der Einmalcode ist kurzlebig und an die beginnende App gebunden

Ein Einmalcode MUSS nach zwei Minuten verfallen und DARF nur einmal eingelöst werden. Ohne den
passenden Nachweis der App, die die Anmeldung begonnen hat, DARF er keinen Zugangsschlüssel
liefern. Ein Fehlschlag MUSS maschinenlesbar beantwortet werden und DARF nicht erkennen lassen,
welche Angabe falsch war. Im Modus `none` DARF es diese Anmeldung nicht geben.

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

- **WHEN** im Modus `none` der Beginn oder die Einlösung dieser Anmeldung
  angefragt wird
- **THEN** antwortet der Dienst mit „nicht gefunden“ (404)
