# web-zugang Specification

## Purpose

Regelt, wer die Weboberfläche bedienen darf. Wahlweise ist sie anmeldefrei (Betrieb im lokalen
Netz) oder durch eine Anmeldung geschützt, die die angebundene Paperless-Instanz prüft, sodass
der Dienst auch öffentlich erreichbar betrieben werden kann.

## Requirements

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
- der Agenten-Endpunkt `/mcp` und die OAuth-Erkennungspfade unter `/.well-known/`; dort gilt
  statt der Sitzung die Token-Prüfung des Agentenzugangs bzw. die Antwort 404

Eine Sitzung kann durch das Sitzungsmerkmal der Weboberfläche oder durch einen
Zugangsschlüssel nachgewiesen werden. Ein Agenten-Token weist keine Sitzung nach. Eine
automatisch erzeugte Schnittstellenbeschreibung DARF in keinem Modus abrufbar sein.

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

#### Scenario: Agenten-Endpunkt ohne Sitzung

- **WHEN** ein Agent `/mcp` ohne Sitzung, aber mit gültigem Agenten-Token aufruft
- **THEN** leitet der Dienst nicht zur Anmeldung um und bearbeitet die Anfrage

#### Scenario: Ähnlicher Pfad

- **WHEN** jemand ohne Sitzung `/mcp-test` oder `/mcpx` aufruft
- **THEN** gilt die Anmeldung wie für jeden anderen Pfad

### Requirement: Das Rücksprungziel bleibt innerhalb des Dienstes

Der Dienst MUSS nach der Anmeldung ausschließlich zu Pfaden des eigenen Dienstes
weiterleiten. Ein Rücksprungziel, das auf eine andere Adresse verweist, MUSS durch die
Startseite ersetzt werden.

#### Scenario: Fremdes Rücksprungziel

- **WHEN** die Anmeldeseite mit einem Rücksprungziel auf eine fremde Adresse aufgerufen und die
  Anmeldung erfolgreich abgeschlossen wird
- **THEN** landet die Person auf der Startseite des Dienstes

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

### Requirement: Das Sitzungsmerkmal ist gegen Mitlesen und Fremdzugriff geschützt

Das Merkmal, an dem der Dienst eine Sitzung erkennt, MUSS gegen Veränderung gesichert sein,
DARF für Skripte der Seite nicht lesbar sein und DARF vom Browser nicht bei Anfragen
mitgeschickt werden, die von einer anderen Website ausgehen. Ist `SESSION_COOKIE_SECURE`
eingeschaltet, DARF es nur über verschlüsselte Verbindungen übertragen werden. Ohne die
Angabe MUSS es auch über unverschlüsselte Verbindungen funktionieren.

#### Scenario: Verändertes Sitzungsmerkmal

- **WHEN** eine Anfrage ein verändertes oder selbst erstelltes Sitzungsmerkmal mitschickt
- **THEN** behandelt der Dienst sie wie eine Anfrage ohne Sitzung

#### Scenario: Betrieb hinter einem HTTPS-Proxy

- **WHEN** `SESSION_COOKIE_SECURE` eingeschaltet ist und die Oberfläche über HTTPS aufgerufen
  wird
- **THEN** funktioniert die Anmeldung, und das Sitzungsmerkmal ist auf verschlüsselte
  Verbindungen beschränkt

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

### Requirement: Anmeldeversuche werden ohne Geheimnisse protokolliert

Der Dienst MUSS jede fehlgeschlagene, abgelehnte oder gebremste Anmeldung mit Zeitpunkt und
Absenderadresse protokollieren, soweit bekannt auch mit dem Nutzernamen. Codes, Schlüssel und
Geheimnisse der Anmeldung DÜRFEN in keinem Protokoll erscheinen (Einzelheiten in
`plattform-anmeldung`).

#### Scenario: Fehlversuch im Protokoll

- **WHEN** die Plattform eine Anmeldung ablehnt
- **THEN** enthält das Protokoll Zeitpunkt, Absenderadresse und Ergebnis, aber keinen Code und
  keinen Schlüssel

### Requirement: Die Oberfläche setzt schützende Antwort-Header

Der Dienst MUSS in jedem Modus mit jeder Seite Angaben ausliefern, die verhindern, dass die
Oberfläche in fremde Seiten eingebettet wird, die das Nachladen von Skripten und
Stylesheets auf die eigene Adresse beschränken, die keine vollständigen Adressen an fremde
Seiten weitergeben und die das Umdeuten von Inhaltstypen durch den Browser unterbinden.
Die bestehende Oberfläche MUSS mit diesen Angaben unverändert funktionieren.

#### Scenario: Einbettung in eine fremde Seite

- **WHEN** eine fremde Seite die Oberfläche in einem Rahmen einbetten will
- **THEN** verweigert der Browser die Darstellung

#### Scenario: Oberfläche mit Schutzangaben

- **WHEN** die Oberfläche mit diesen Angaben aufgerufen wird
- **THEN** funktionieren Live-Aktualisierung, Upload, Vorschaubilder und alle Aktionen wie
  zuvor

### Requirement: Der Zugangsschlüssel weist eine Sitzung nach

Der Dienst MUSS einen Zugangsschlüssel, den der Client im Kopf der Anfrage mitschickt, als
Nachweis einer Sitzung anerkennen, gleichwertig zum Sitzungsmerkmal der Weboberfläche. Für
die so nachgewiesene Sitzung MÜSSEN dieselben Regeln gelten:

- 30 Tage gleitend ab der letzten Nutzung, höchstens 90 Tage ab der Anmeldung
- gültig nur, solange der Dienst die Sitzung führt
- ungültig nach einem Wechsel des Sitzungsgeheimnisses

Ein Zugangsschlüssel MUSS gegen Veränderung gesichert sein. Seine Gültigkeit DARF NICHT
davon abhängen, dass der Client ihn erneuert, solange die Sitzung besteht. Schickt eine
Anfrage einen Zugangsschlüssel mit, MUSS allein dieser über die Sitzung entscheiden. Ein
zusätzlich mitgeschicktes Sitzungsmerkmal bleibt dann unbeachtet. Eine App MUSS ihre Sitzung
über die Schnittstelle beenden können. Danach MUSS der Schlüssel ungültig sein, und andere
Sitzungen derselben Person MÜSSEN unberührt bleiben.

#### Scenario: Regelmäßige Nutzung durch die App

- **WHEN** eine App ihren Zugangsschlüssel mindestens alle 30 Tage benutzt
- **THEN** bleibt er gültig, höchstens aber 90 Tage ab der Anmeldung, ohne dass die App einen
  neuen Schlüssel beziehen muss

#### Scenario: Veränderter Zugangsschlüssel

- **WHEN** eine Anfrage einen veränderten oder selbst erstellten Zugangsschlüssel mitschickt
- **THEN** behandelt der Dienst sie wie eine Anfrage ohne Sitzung

#### Scenario: Abmelden der App

- **WHEN** eine App sich über die Schnittstelle abmeldet
- **THEN** wird jede weitere Anfrage mit diesem Schlüssel wie eine Anfrage ohne Sitzung
  behandelt, und eine Sitzung derselben Person im Browser bleibt bestehen

#### Scenario: Sitzungsgeheimnis gewechselt

- **WHEN** der Dienst mit einem anderen `LECTOR_SECRET_KEY` neu startet
- **THEN** ist jeder zuvor ausgegebene Zugangsschlüssel ungültig
