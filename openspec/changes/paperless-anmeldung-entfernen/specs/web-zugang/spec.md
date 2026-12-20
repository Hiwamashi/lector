## MODIFIED Requirements

### Requirement: Der Zugangsmodus wird über `AUTH_MODE` gewählt

Der Dienst MUSS zwei Zugangsmodi kennen, wählbar über `AUTH_MODE`: `none` (ohne Anmeldung) und
`oidc` (Anmeldung über die Plattform, siehe `plattform-anmeldung`). `oidc` heißt im Folgenden
Anmeldemodus. Fehlt die Angabe, MUSS `none` gelten. Ein unbekannter Wert MUSS den Start mit
einer Begründung verhindern. Für den früheren Wert `paperless` MUSS die Begründung ausdrücklich
sagen, dass die Anmeldung über Paperless entfallen ist und `oidc` zu setzen ist. Bei `oidc`
MÜSSEN `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` und `LECTOR_PUBLIC_URL` gesetzt
sein, und Aussteller wie öffentliche Adresse MÜSSEN verschlüsselt erreichbar sein (`https`).
Diese Prüfungen folgen denselben Regeln wie die übrige Startprüfung. Insbesondere MÜSSEN alle
Beanstandungen gemeinsam gemeldet werden.

#### Scenario: Ohne Angabe läuft der Dienst anmeldefrei

- **WHEN** der Dienst ohne `AUTH_MODE` gestartet und die Weboberfläche aufgerufen wird
- **THEN** ist sie ohne Anmeldung vollständig bedienbar

#### Scenario: Unbekannter Zugangsmodus

- **WHEN** der Dienst mit `AUTH_MODE=offen` gestartet wird
- **THEN** startet er nicht und nennt `AUTH_MODE` als beanstandete Angabe

#### Scenario: Früherer Modus `paperless`

- **WHEN** der Dienst mit `AUTH_MODE=paperless` gestartet wird
- **THEN** startet er nicht, nennt `AUTH_MODE` als beanstandete Angabe und weist darauf hin, dass
  die Anmeldung über Paperless entfallen ist und `AUTH_MODE=oidc` zu setzen ist

#### Scenario: Anmeldung über Paperless ohne Paperless-Adresse

- **WHEN** der Dienst mit `AUTH_MODE=paperless` und leerem `PAPERLESS_URL` gestartet wird,
  während die übrigen Paperless-Funktionen ausgeschaltet sind
- **THEN** startet er nicht und nennt `AUTH_MODE` als beanstandete Angabe, nicht `PAPERLESS_URL`

#### Scenario: Anmeldung über die Plattform mit unvollständiger Angabe

- **WHEN** der Dienst mit `AUTH_MODE=oidc` gestartet wird und `OIDC_CLIENT_SECRET` leer sowie
  `LECTOR_PUBLIC_URL` mit `http://` angegeben ist
- **THEN** startet er nicht und nennt beide Angaben gemeinsam als beanstandet

#### Scenario: Anmeldung über die Plattform ohne Paperless-Adresse

- **WHEN** der Dienst mit `AUTH_MODE=oidc`, vollständigen OIDC-Angaben und leerem `PAPERLESS_URL`
  gestartet wird, während die übrigen Paperless-Funktionen ausgeschaltet sind
- **THEN** startet er

### Requirement: In einem Anmeldemodus ist die Oberfläche nur nach Anmeldung zugänglich

In jedem Anmeldemodus MUSS jeder Bereich des Dienstes eine gültige Sitzung verlangen,
einschließlich nachgeladener Seitenteile, des Ereignisstroms für Live-Aktualisierungen, des
Datei-Uploads, aller Aktionen und der App-Schnittstelle. Ohne Anmeldung zugänglich bleiben
MÜSSEN ausschließlich:

- der Health-Endpunkt
- die statischen Ressourcen (Stylesheets, Skripte, Symbole)
- die Anmeldeseite selbst und die Rückkehradresse der Plattform-Anmeldung
- die Selbstauskunft der App-Schnittstelle sowie Beginn und Einlösung der vermittelten
  App-Anmeldung

Eine Sitzung kann durch das Sitzungsmerkmal der Weboberfläche oder durch einen
Zugangsschlüssel nachgewiesen werden. Eine automatisch erzeugte Schnittstellenbeschreibung
DARF in keinem Modus abrufbar sein.

#### Scenario: Seitenaufruf ohne Sitzung

- **WHEN** eine Seite der Oberfläche ohne gültige Sitzung aufgerufen wird
- **THEN** wird zur Anmeldeseite weitergeleitet, und die aufgerufene Seite wird als
  Rücksprungziel mitgegeben

#### Scenario: Nachgeladener Seitenteil oder Ereignisstrom ohne Sitzung

- **WHEN** ein nachgeladener Seitenteil oder der Ereignisstrom ohne gültige Sitzung angefragt
  wird
- **THEN** antwortet der Dienst mit dem Status „nicht angemeldet“ (401) statt mit Inhalt, und
  die geöffnete Oberfläche wechselt von sich aus zur Anmeldeseite

#### Scenario: Aktion ohne Sitzung

- **WHEN** ein Upload oder eine Aktion (z. B. als bezahlt markieren, Export auslösen) ohne
  gültige Sitzung abgeschickt wird
- **THEN** wird die Aktion nicht ausgeführt

#### Scenario: App-Schnittstelle ohne Sitzung

- **WHEN** ein Bereich der App-Schnittstelle außer Selbstauskunft und Anmeldung ohne gültige
  Sitzung angefragt wird
- **THEN** antwortet der Dienst mit 401 und führt nichts aus

#### Scenario: Health-Endpunkt ohne Sitzung

- **WHEN** der Health-Endpunkt in einem Anmeldemodus ohne Sitzung abgefragt wird
- **THEN** antwortet er wie ohne Zugangsschutz

#### Scenario: Schnittstellenbeschreibung

- **WHEN** die Pfade `/docs`, `/redoc` oder `/openapi.json` aufgerufen werden, gleich in
  welchem Modus und ob mit oder ohne Sitzung
- **THEN** liefert der Dienst keine Schnittstellenbeschreibung aus

### Requirement: Eine Sitzung gilt gleitend 30 Tage

Eine Sitzung MUSS 30 Tage nach der letzten Nutzung der Oberfläche ablaufen. Jede Nutzung
MUSS die Frist neu beginnen lassen. Unabhängig davon MUSS jede Sitzung spätestens 90 Tage
nach der Anmeldung enden. Der Dienst MUSS jede Sitzung selbst kennen. Eine Sitzung
ist nur gültig, solange der Dienst sie als bestehend führt, nicht schon dadurch, dass ein
Browser ein formal gültiges Sitzungsmerkmal vorzeigt. Sitzungen MÜSSEN einen Neustart des
Dienstes überstehen. Ändert der Betreiber das Sitzungsgeheimnis (`LECTOR_SECRET_KEY`),
MÜSSEN alle bestehenden Sitzungen ungültig werden. Ist kein Sitzungsgeheimnis konfiguriert,
MUSS der Dienst beim ersten Start eines erzeugen und dauerhaft neben seiner Datenbank
aufbewahren. Jede Sitzung MUSS den Anmeldeweg kennen, über den sie entstanden ist. Beim Start MÜSSEN alle
Sitzungen ungültig werden, die nicht über den Anmeldeweg des geltenden Modus entstanden sind,
insbesondere alle noch vorhandenen Sitzungen aus der früheren Paperless-Anmeldung.

#### Scenario: Regelmäßige Nutzung

- **WHEN** eine angemeldete Person die Oberfläche mindestens alle 30 Tage nutzt
- **THEN** bleibt sie ohne erneute Anmeldung angemeldet, höchstens aber 90 Tage ab der
  Anmeldung

#### Scenario: Absolute Höchstdauer erreicht

- **WHEN** seit der Anmeldung mehr als 90 Tage vergangen sind, auch bei täglicher Nutzung
- **THEN** ist die Sitzung ungültig, und der nächste Aufruf führt zur Anmeldeseite

#### Scenario: Längere Pause

- **WHEN** eine Sitzung länger als 30 Tage nicht genutzt wurde
- **THEN** ist sie ungültig, und der nächste Aufruf führt zur Anmeldeseite

#### Scenario: Neustart des Dienstes

- **WHEN** der Dienst ohne Änderung des Sitzungsgeheimnisses neu startet
- **THEN** bleiben bestehende Sitzungen gültig

#### Scenario: Sitzungsgeheimnis gewechselt

- **WHEN** der Dienst mit einem anderen `LECTOR_SECRET_KEY` neu startet
- **THEN** ist jede zuvor ausgestellte Sitzung ungültig

#### Scenario: Wechsel des Anmeldemodus

- **WHEN** der Dienst nach Betrieb mit `AUTH_MODE=paperless` erstmals mit `AUTH_MODE=oidc` startet
  und noch Sitzungen oder Zugangsschlüssel aus der Paperless-Anmeldung kennt
- **THEN** ist jede dieser Sitzungen und jeder dieser Zugangsschlüssel ungültig, und der nächste
  Aufruf führt zur Plattform-Anmeldung

#### Scenario: Rückfall auf die Paperless-Anmeldung

- **WHEN** der Dienst mit `AUTH_MODE=paperless` gestartet werden soll
- **THEN** startet er nicht; einen Rückfall auf die Paperless-Anmeldung gibt es nicht mehr

### Requirement: Eine Person kann sich abmelden

Im Anmeldemodus MUSS die Oberfläche auf jeder Seite eine Möglichkeit zum Abmelden
anbieten. Nach dem Abmelden MUSS die bisherige Sitzung beim Dienst selbst ungültig sein,
auch für jede Kopie ihres Sitzungsmerkmals. Andere Sitzungen derselben Person (z. B. auf
einem anderen Gerät) MÜSSEN davon unberührt bleiben. Im Modus `none` DARF keine
Abmeldemöglichkeit angezeigt werden.

#### Scenario: Abmelden

- **WHEN** eine angemeldete Person sich abmeldet
- **THEN** ist ihre Sitzung beim Dienst ungültig, und weitere Aufrufe verlangen eine neue Anmeldung

#### Scenario: Kopiertes Sitzungsmerkmal nach dem Abmelden

- **WHEN** jemand eine Kopie des Sitzungsmerkmals besitzt und die Person sich anschließend
  abmeldet
- **THEN** wird auch die Kopie wie eine Anfrage ohne Sitzung behandelt

#### Scenario: Zweites Gerät bleibt angemeldet

- **WHEN** eine Person auf zwei Geräten angemeldet ist und sich auf einem abmeldet
- **THEN** bleibt sie auf dem anderen Gerät angemeldet

#### Scenario: Abmelden im Modus `oidc`

- **WHEN** eine angemeldete Person sich im Modus `oidc` abmeldet
- **THEN** ist ihre Sitzung beim Dienst ungültig, und es geht weiter, wie in
  `plattform-anmeldung` geregelt

### Requirement: Anmeldeversuche werden ohne Geheimnisse protokolliert

Der Dienst MUSS jede fehlgeschlagene, abgelehnte oder gebremste Anmeldung mit Zeitpunkt und
Absenderadresse protokollieren, soweit bekannt auch mit dem Nutzernamen. Codes, Schlüssel und
Geheimnisse der Anmeldung DÜRFEN in keinem Protokoll erscheinen (Einzelheiten in
`plattform-anmeldung`).

#### Scenario: Fehlversuch im Protokoll

- **WHEN** die Plattform eine Anmeldung ablehnt
- **THEN** enthält das Protokoll Zeitpunkt, Absenderadresse und Ergebnis, aber keinen Code und
  keinen Schlüssel

### Requirement: Zustandsändernde Anfragen müssen von der eigenen Oberfläche stammen

Im Anmeldemodus MUSS der Dienst jede zustandsändernde Anfrage (Abmelden, Upload und alle
Aktionen) ablehnen, deren Herkunftsangabe des Browsers nicht auf die eigene
Adresse des Dienstes verweist oder fehlt. Das gilt auch für Anfragen von anderen Adressen
derselben übergeordneten Domain (z. B. eine Schwester-Subdomain), weil der Browser das
Sitzungsmerkmal dorthin ebenfalls mitschickt. Ausgenommen sind Anfragen, die ihre Sitzung
durch einen Zugangsschlüssel nachweisen, sowie die Einlösung des Einmalcodes der vermittelten App-Anmeldung. Ein
Browser schickt beides nicht von sich aus mit. Der Dienst DARF fremden Websites nicht
erlauben, Anfragen mit Zugangsschlüssel aus dem Browser heraus zu stellen.

#### Scenario: Formular einer anderen Subdomain

- **WHEN** eine Seite unter einer anderen Subdomain derselben Domain eine angemeldete Person
  dazu bringt, eine Aktion an den Dienst abzuschicken
- **THEN** lehnt der Dienst die Anfrage ab und führt die Aktion nicht aus

#### Scenario: Aktion aus der eigenen Oberfläche

- **WHEN** eine angemeldete Person eine Aktion über die Oberfläche des Dienstes auslöst
- **THEN** wird sie ausgeführt, auch wenn der Dienst hinter einem Proxy unter einer
  öffentlichen Adresse erreichbar ist

#### Scenario: Aktion der App ohne Herkunftsangabe

- **WHEN** eine App mit gültigem Zugangsschlüssel und ohne Herkunftsangabe eine Datei übergibt
  oder einen Vorgang freigibt
- **THEN** wird die Anfrage ausgeführt

#### Scenario: Fremde Website versucht eine Anfrage mit Zugangsschlüssel

- **WHEN** eine Seite einer fremden Adresse im Browser eine Anfrage mit Zugangsschlüssel an
  den Dienst stellen will
- **THEN** gibt der Dienst ihr keine Erlaubnis dazu, und der Browser führt die Anfrage nicht aus

## REMOVED Requirements

### Requirement: Die Anmeldung wird von Paperless geprüft

**Reason**: Die Anmeldung läuft ausschließlich über die KIT-Plattform (`plattform-anmeldung`).
Der Modus `paperless` war nur der Rückfall für den Übergang und ist abgenommen worden.
**Migration**: `AUTH_MODE=oidc` mit den OIDC-Angaben setzen. Personen melden sich über die
Plattform an; Zugang erteilt die Plattform.

### Requirement: Ist Paperless nicht erreichbar, schlägt nur die neue Anmeldung fehl

**Reason**: Paperless prüft keine Anmeldungen mehr. Den Ausfall der Plattform regelt
`plattform-anmeldung`.
**Migration**: Keine.

### Requirement: Wiederholte Fehlversuche werden gebremst

**Reason**: Ohne Passwort-Anmeldung gibt es beim Dienst keine Fehlversuche zu raten. Passwörter
und deren Bremse verwaltet die Plattform. Den Beginn der App-Anmeldung bremst
`plattform-anmeldung` weiterhin.
**Migration**: Keine.

### Requirement: Eine App meldet sich über die Schnittstelle an und erhält einen Zugangsschlüssel

**Reason**: Die Passwort-Anmeldung der App-Schnittstelle entfällt. Apps melden sich über die vom
Dienst vermittelte Plattform-Anmeldung an (`plattform-anmeldung`), der Zugangsschlüssel bleibt
derselbe.
**Migration**: App-Build mit Plattform-Anmeldung verwenden (ab 0.1.0 (3)).
