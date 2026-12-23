## MODIFIED Requirements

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
