# korrespondenten-zusammenfuehren Specification

## Purpose
Korrespondenten-Dubletten in Paperless finden (Namensvergleich und KI-Bewertung), nach Rückfrage
zusammenführen, protokollieren und rückgängig machen. Tags und Dokumenttypen bleiben außen vor.

## Requirements

### Requirement: Seite zum Zusammenführen von Korrespondenten

Ist das Archiv aktiv, MUSS Lector das Zusammenführen von Korrespondenten als Bereich der Seite
„Stammdaten zusammenführen“ anbieten, die aus dem Archiv erreichbar ist und dieselbe Anmeldung
verlangt wie die übrige Oberfläche. Der Bereich MUSS die Kandidatengruppen der letzten Suche zeigen,
je Eintrag mit Name und Zahl der Dokumente, und die Suche auf Knopfdruck neu starten lassen. Die
bisherige Adresse der Seite MUSS auf diesen Bereich weiterleiten. Ist keine Paperless-Anbindung
konfiguriert, DARF die Seite NICHT erreichbar sein.

#### Scenario: Aufruf aus dem Archiv

- **WHEN** der angemeldete Nutzer im Archiv „Stammdaten zusammenführen“ wählt
- **THEN** zeigt Lector den Bereich Korrespondenten mit den Kandidatengruppen der letzten Suche,
  Namen und Dokumentzahlen

#### Scenario: Alte Adresse

- **WHEN** jemand die bisherige Adresse „Korrespondenten zusammenführen“ aufruft
- **THEN** leitet Lector auf den Bereich Korrespondenten der Stammdaten-Seite weiter

#### Scenario: Archiv nicht aktiv

- **WHEN** keine Paperless-Anbindung konfiguriert ist und jemand die Seite direkt aufruft
- **THEN** antwortet Lector wie bei anderen Archivseiten ohne Anbindung und zeigt keine Kandidaten

### Requirement: Kandidaten per Namensvergleich

Die Kandidatensuche MUSS alle Korrespondenten aus Paperless lesen und Einträge gruppieren, deren
Namen nach Vereinheitlichung gleich oder sehr ähnlich sind. Die Vereinheitlichung MUSS Groß- und
Kleinschreibung, Satzzeichen, Leerraum und übliche Rechtsformen (z. B. GmbH, AG, KG, e. V.)
ignorieren. Eine Gruppe MUSS mindestens zwei Einträge haben. Der Namensvergleich MUSS ohne externe
Dienste auskommen.

#### Scenario: Rechtsform und Schreibweise

- **WHEN** es die Korrespondenten „Stadtwerke Kiel“ und „Stadtwerke Kiel AG“ gibt
- **THEN** erscheinen beide in einer Kandidatengruppe

#### Scenario: Ohne KI-Bewertung

- **WHEN** die KI-Bewertung nicht eingerichtet ist und der Nutzer die Suche startet
- **THEN** zeigt Lector die Gruppen aus dem Namensvergleich ohne KI-Urteil und sendet nichts an
  einen externen Dienst

### Requirement: KI-Bewertung der Kandidaten

Ist die KI-Bewertung eingeschaltet, MUSS Lector die Namen und Dokumentzahlen aller Korrespondenten
an die Anthropic-API senden. Die KI MUSS weitere Gruppen vorschlagen dürfen und jede Gruppe als
„dieselbe Organisation“, „verschieden“ oder „unsicher“ bewerten, mit kurzer Begründung und einem
Vorschlag, welcher Name bleibt. Die KI DARF NICHT selbst zusammenführen. Schlägt der Aufruf fehl,
MUSS Lector die Gruppen aus dem Namensvergleich zeigen und den Fehler nennen.

#### Scenario: Eingeschaltet ohne ausdrückliche Angabe

- **WHEN** ein Anthropic-Schlüssel konfiguriert ist und der Schalter für die KI-Bewertung fehlt
- **THEN** ist die KI-Bewertung eingeschaltet

#### Scenario: Unterschiedliche Schreibweise ohne gemeinsamen Wortlaut

- **WHEN** es „DB Fernverkehr“ und „Deutsche Bahn AG“ gibt und die KI-Bewertung eingeschaltet ist
- **THEN** kann die Gruppe als KI-Vorschlag erscheinen, mit Urteil, Begründung und vorgeschlagenem
  Namen

#### Scenario: KI hält eine Gruppe für verschieden

- **WHEN** der Namensvergleich „Müller GmbH“ und „Müller & Söhne KG“ gruppiert und die KI sie als
  verschieden bewertet
- **THEN** zeigt Lector die Gruppe mit dem Urteil „verschieden“ und zeigt sie erst nach den
  wahrscheinlichen Dubletten

#### Scenario: KI nicht erreichbar

- **WHEN** die Anthropic-API mit einem Fehler antwortet
- **THEN** zeigt Lector die Gruppen aus dem Namensvergleich und den Hinweis, dass die KI-Bewertung
  fehlgeschlagen ist

### Requirement: Zusammenführen nach Bestätigung

Der Nutzer MUSS aus einer Gruppe die Einträge wählen, die zusammengeführt werden, und den Eintrag,
dessen Name bleibt. Vor dem Zusammenführen MUSS eine Rückfrage erscheinen mit dem bleibenden Namen,
den wegfallenden Namen, der Zahl der umzuhängenden Dokumente und dem Hinweis, dass wegfallende
Einträge in Paperless gelöscht werden und ihre Zuordnungsregeln entfallen. Ohne Bestätigung DARF
Lector nichts ändern.

#### Scenario: Zwei Einträge zusammenführen

- **WHEN** der Nutzer „Telekom“ (12 Dokumente) in „Telekom Deutschland GmbH“ (30 Dokumente)
  zusammenführt und bestätigt
- **THEN** hängt Lector die 12 Dokumente auf „Telekom Deutschland GmbH“ um, löscht „Telekom“ in
  Paperless, und der bleibende Eintrag zählt 42 Dokumente

#### Scenario: Wegfallender Eintrag mit Zuordnungsregel

- **WHEN** ein wegfallender Eintrag in Paperless eine automatische Zuordnung hat
- **THEN** nennt die Rückfrage diese Zuordnung und dass sie mit dem Eintrag entfällt

#### Scenario: Abbrechen

- **WHEN** der Nutzer die Rückfrage abbricht
- **THEN** bleiben alle Dokumente und Korrespondenten unverändert

### Requirement: Reihenfolge und Fehler beim Zusammenführen

Lector MUSS erst alle Dokumente eines wegfallenden Eintrags umhängen und prüfen, dass ihm keine
Dokumente mehr zugeordnet sind, bevor es ihn löscht. Schlägt das Umhängen fehl, DARF Lector den
Eintrag NICHT löschen. Lehnt Paperless eine Änderung mangels Rechten ab, MUSS Lector das als
fehlende Berechtigung melden. Ein Teilergebnis MUSS im Protokoll stehen und rückgängig zu machen
sein.

#### Scenario: Umhängen schlägt fehl

- **WHEN** Paperless die Sammeländerung für einen wegfallenden Eintrag ablehnt
- **THEN** löscht Lector diesen Eintrag nicht, zeigt den Fehler und protokolliert, was bis dahin
  geändert wurde

#### Scenario: Paperless-Nutzer ohne Superuser-Rechte

- **WHEN** Lectors Paperless-Nutzer kein Superuser ist
- **THEN** führt Lector nicht zusammen und meldet, dass dafür ein Superuser nötig ist, weil sonst
  Dokumente ohne Leserecht ihren Korrespondenten verlieren würden

#### Scenario: Fehlende Rechte

- **WHEN** Lectors Paperless-Token keinen Korrespondenten löschen darf
- **THEN** meldet Lector, dass die Berechtigung in Paperless fehlt; die umgehängten Dokumente stehen
  im Protokoll und lassen sich zurückhängen

### Requirement: Lectors eigene Daten folgen der Zusammenführung

Nach dem Zusammenführen MÜSSEN Lectors gespeicherte Rechnungsdaten, die einen wegfallenden Namen
tragen, sofort den bleibenden Namen tragen. Auswahllisten und Filter in Lector DÜRFEN die
wegfallenden Einträge danach NICHT mehr anbieten. Beim Rückgängigmachen MÜSSEN die Rechnungsdaten
der zurückgehängten Dokumente wieder den alten Namen tragen.

#### Scenario: Kontext-Historie zusammengelegt

- **WHEN** Rechnungen unter „Telekom“ und „Telekom Deutschland GmbH“ gespeichert sind und
  zusammengeführt wird
- **THEN** führt Lector alle diese Rechnungen unter „Telekom Deutschland GmbH“

#### Scenario: Auswahl im Bearbeiten-Modus

- **WHEN** der Nutzer nach dem Zusammenführen ein Dokument bearbeitet
- **THEN** bietet die Korrespondenten-Auswahl den wegfallenden Namen nicht mehr an

### Requirement: Protokoll und Rückgängig

Lector MUSS jede Zusammenführung mit Zeitpunkt, angemeldetem Nutzer, bleibendem Eintrag, den
Einstellungen jedes wegfallenden Eintrags (Name, Zuordnung, Berechtigungen) und den umgehängten
Dokumenten protokollieren. Die Seite MUSS die Zusammenführungen zeigen und Rückgängig anbieten,
solange der bleibende Eintrag existiert. Rückgängig MUSS die Einträge neu anlegen und nur Dokumente
zurückhängen, die noch beim bleibenden Eintrag liegen, und die übrigen nennen.

#### Scenario: Rückgängig ohne spätere Änderungen

- **WHEN** der Nutzer eine Zusammenführung rückgängig macht und seither kein Dokument geändert wurde
- **THEN** gibt es „Telekom“ wieder mit seiner früheren Zuordnung, und die 12 Dokumente liegen
  wieder dort

#### Scenario: Dokument inzwischen anders zugeordnet

- **WHEN** eines der umgehängten Dokumente inzwischen einem dritten Korrespondenten zugeordnet ist
- **THEN** lässt Lector dieses Dokument unverändert und nennt es im Ergebnis

#### Scenario: Doppelt rückgängig

- **WHEN** eine Zusammenführung schon rückgängig gemacht wurde
- **THEN** bietet Lector für sie kein weiteres Rückgängig an

### Requirement: Abgelehnte Gruppen

Der Nutzer MUSS eine Gruppe als „kein Duplikat“ markieren können. Lector MUSS sich die Markierung
dauerhaft merken und dieselbe Kombination von Korrespondenten bei späteren Suchen nicht mehr als
Kandidat zeigen. Kommt ein weiterer Eintrag zur Gruppe hinzu, MUSS die Gruppe wieder erscheinen. Die
Markierung MUSS sich zurücknehmen lassen.

#### Scenario: Gruppe ausblenden

- **WHEN** der Nutzer „Müller GmbH“ und „Müller & Söhne KG“ als „kein Duplikat“ markiert und die
  Suche neu startet
- **THEN** erscheint diese Gruppe nicht mehr

#### Scenario: Markierung zurücknehmen

- **WHEN** der Nutzer die Markierung in der Liste abgelehnter Gruppen zurücknimmt
- **THEN** kann die Gruppe bei der nächsten Suche wieder erscheinen
