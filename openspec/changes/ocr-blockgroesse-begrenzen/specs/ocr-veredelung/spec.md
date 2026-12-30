# Spec Delta

## ADDED Requirements

### Requirement: Scanseiten werden nicht über ihre Bildauflösung hinaus gerendert

Der Dienst MUSS PDF-Seiten mit 200 dpi rendern. Eine reine Scanseite (nur Bilder, höchstens unsichtbarer Text) DARF er NICHT über die höchste Auflösung ihrer Bilder hinaus rendern; die lange Kante MUSS dabei mindestens 2339 Pixel erreichen (A4 bei 200 dpi), soweit 200 dpi das hergeben. Lässt sich die Bildauflösung nicht sicher bestimmen, MÜSSEN 200 dpi gelten.

#### Scenario: Scan mit zu groß angegebenem Seitenformat

- **WHEN** eine PDF-Seite nur ein Bild mit 1239 × 1752 Pixeln enthält und mit 1239 × 1752 pt angegeben ist
- **THEN** hat das gerenderte Seitenbild eine lange Kante von 2339 Pixeln statt 4867

#### Scenario: Scan mit unsichtbarem Textlayer

- **WHEN** eine solche Seite zusätzlich einen unsichtbaren Textlayer enthält, etwa weil sie ein früheres Ergebnis von Lector ist
- **THEN** wird sie wie eine reine Scanseite gerendert

#### Scenario: Seite mit sichtbarem Text oder Vektorinhalt

- **WHEN** eine großformatige Seite neben Bildern sichtbaren Text oder Vektorgrafik enthält
- **THEN** wird sie mit 200 dpi gerendert

#### Scenario: Echtes Großformat mit hoher Auflösung

- **WHEN** eine Scanseite im Format A2 ein Bild mit mindestens 200 dpi enthält
- **THEN** wird sie mit 200 dpi gerendert

#### Scenario: Seite bis A4

- **WHEN** eine Seite höchstens das Format A4 hat
- **THEN** wird sie unabhängig von der Bildauflösung mit 200 dpi gerendert

### Requirement: Zu große Blöcke werden auf mehrere Anfragen verteilt

Der Dienst MUSS vor dem Senden sicherstellen, dass keine Anfrage die Größengrenze der Engine überschreitet (Document AI: 41.943.040 Bytes je Dokument). Ist ein Block größer, MUSS er ihn auf mehrere Anfragen mit jeweils aufeinanderfolgenden Seiten verteilen und die Ergebnisse in der ursprünglichen Reihenfolge zu einem Blockergebnis zusammenführen.

#### Scenario: Block über der Größengrenze

- **WHEN** ein Block mit 15 Seiten die Größengrenze überschreitet
- **THEN** geht er in mehreren Anfragen unter der Grenze an die Engine, jede Seite genau einmal

#### Scenario: Textlayer bleibt der richtigen Seite zugeordnet

- **WHEN** ein Block aufgeteilt wurde
- **THEN** liegt der erkannte Text im Ergebnis-PDF auf derselben Seite wie ohne Aufteilung

#### Scenario: Block unter der Größengrenze

- **WHEN** ein Block die Größengrenze einhält
- **THEN** geht er wie bisher in genau einer Anfrage an die Engine

#### Scenario: Aufgeteilter Block wird bewahrt

- **WHEN** alle Anfragen eines aufgeteilten Blocks erfolgreich waren und ein späterer Block scheitert
- **THEN** verwendet der Wiederholversuch das bewahrte Ergebnis des ganzen Blocks, und Fortschritt und Verlauf zählen ihn als einen Block

### Requirement: Eine einzelne Seite über der Größengrenze scheitert verständlich

Überschreitet eine einzelne Seite die Größengrenze der Engine, MUSS der Dienst den Vorgang ohne Anfrage für diesen Block und ohne Wiederholversuch auf `failed` setzen. Die Fehlermeldung MUSS die Seite, ihre Größe und die Grenze nennen.

#### Scenario: Einzelne Seite ist zu groß

- **WHEN** Seite 4 eines Dokuments allein größer ist als die Grenze
- **THEN** geht für ihren Block keine Anfrage an die Engine, der Vorgang endet sofort in `failed`, und die Meldung nennt Seite 4, ihre Größe und die Grenze
