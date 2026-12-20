# Spec Delta

## RENAMED Requirements

- FROM: ### Requirement: Im Modus `paperless` ist die Oberfläche nur nach Anmeldung zugänglich
- TO: ### Requirement: In einem Anmeldemodus ist die Oberfläche nur nach Anmeldung zugänglich

## MODIFIED Requirements

### Requirement: Der Zugangsmodus wird über `AUTH_MODE` gewählt

Der Dienst MUSS drei Zugangsmodi kennen, wählbar über `AUTH_MODE`: `none` (ohne Anmeldung),
`oidc` (Anmeldung über die Plattform, siehe `plattform-anmeldung`) und `paperless` (Anmeldung
über Paperless, nur noch für den Übergang). `oidc` und `paperless` heißen im Folgenden
Anmeldemodi. Fehlt die Angabe, MUSS `none` gelten. Ein unbekannter Wert MUSS den Start mit
einer Begründung verhindern. Bei `paperless` MUSS `PAPERLESS_URL` gesetzt sein, unabhängig
davon, ob die übrigen Paperless-Funktionen eingeschaltet sind. Bei `oidc` MÜSSEN `OIDC_ISSUER`,
`OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` und `LECTOR_PUBLIC_URL` gesetzt sein, und Aussteller
wie öffentliche Adresse MÜSSEN verschlüsselt erreichbar sein (`https`). Diese Prüfungen folgen denselben Regeln wie die übrige Startprüfung.
Insbesondere MÜSSEN alle Beanstandungen gemeinsam gemeldet werden.

#### Scenario: Ohne Angabe läuft der Dienst anmeldefrei

- **WHEN** der Dienst ohne `AUTH_MODE` gestartet und die Weboberfläche aufgerufen wird
- **THEN** ist sie ohne Anmeldung vollständig bedienbar

#### Scenario: Unbekannter Zugangsmodus

- **WHEN** der Dienst mit `AUTH_MODE=offen` gestartet wird
- **THEN** startet er nicht und nennt `AUTH_MODE` als beanstandete Angabe

#### Scenario: Anmeldung über Paperless ohne Paperless-Adresse

- **WHEN** der Dienst mit `AUTH_MODE=paperless` und leerem `PAPERLESS_URL` gestartet wird,
  während die übrigen Paperless-Funktionen ausgeschaltet sind
- **THEN** startet er nicht und nennt `PAPERLESS_URL` als beanstandete Angabe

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
- die Anmeldeseite selbst und, im Modus `oidc`, die Rückkehradresse der Plattform-Anmeldung
- die Selbstauskunft und die Anmeldung der App-Schnittstelle (im Modus `oidc` deren Beginn
  und die Einlösung des Einmalcodes)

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
aufbewahren. Jede Sitzung MUSS den Anmeldemodus kennen, in dem sie entstanden ist. Startet der
Dienst in einem anderen Modus, MÜSSEN die Sitzungen aus dem bisherigen Modus ungültig werden.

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

- **WHEN** der Dienst nach Betrieb mit `AUTH_MODE=paperless` mit `AUTH_MODE=oidc` neu startet
- **THEN** ist jede Sitzung und jeder Zugangsschlüssel aus der Paperless-Anmeldung ungültig, und
  der nächste Aufruf führt zur Plattform-Anmeldung

#### Scenario: Rückfall auf die Paperless-Anmeldung

- **WHEN** der Dienst nach Betrieb mit `AUTH_MODE=oidc` wieder mit `AUTH_MODE=paperless` startet
- **THEN** ist jede über die Plattform eröffnete Sitzung ungültig

### Requirement: Eine Person kann sich abmelden

In jedem Anmeldemodus MUSS die Oberfläche auf jeder Seite eine Möglichkeit zum Abmelden
anbieten. Nach dem Abmelden MUSS die bisherige Sitzung beim Dienst selbst ungültig sein,
auch für jede Kopie ihres Sitzungsmerkmals. Andere Sitzungen derselben Person (z. B. auf
einem anderen Gerät) MÜSSEN davon unberührt bleiben. Im Modus `none` DARF keine
Abmeldemöglichkeit angezeigt werden.

#### Scenario: Abmelden

- **WHEN** eine angemeldete Person sich im Modus `paperless` abmeldet
- **THEN** landet sie auf der Anmeldeseite, und weitere Aufrufe verlangen eine neue Anmeldung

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

### Requirement: Zustandsändernde Anfragen müssen von der eigenen Oberfläche stammen

In jedem Anmeldemodus MUSS der Dienst jede zustandsändernde Anfrage (Anmelden, Abmelden,
Upload und alle Aktionen) ablehnen, deren Herkunftsangabe des Browsers nicht auf die eigene
Adresse des Dienstes verweist oder fehlt. Das gilt auch für Anfragen von anderen Adressen
derselben übergeordneten Domain (z. B. eine Schwester-Subdomain), weil der Browser das
Sitzungsmerkmal dorthin ebenfalls mitschickt. Ausgenommen sind Anfragen, die ihre Sitzung
durch einen Zugangsschlüssel nachweisen, sowie die Anmeldung über die App-Schnittstelle einschließlich der Einlösung des Einmalcodes. Ein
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
