# Spec Delta

## REMOVED Requirements

### Requirement: Jede Seite wird vor der Texterkennung aufbereitet

**Reason**: Die Schieflagenkorrektur entfällt (siehe proposal.md). Sie verdrehte gerade Seiten
mit unregelmäßigem Layout, und alle Eingangswege liefern bereits gerade Seiten. Übrig bleibt die
Kontrast-/Graustufenanpassung, die als eigene Anforderung neu gefasst wird.
**Migration**: `PREPROCESS_DESKEW` aus der Konfiguration entfernen; ein verbliebener Wert wird
ignoriert. Die Kontrastanpassung regelt weiter `PREPROCESS_CONTRAST`, siehe „Die Texterkennung
erhält eine kontrastverstärkte Fassung der Seite".

## ADDED Requirements

### Requirement: Die Texterkennung erhält eine kontrastverstärkte Fassung der Seite

Der Dienst MUSS das Bild, das an die Texterkennung geht, in Graustufen mit angehobenem Kontrast
bereitstellen. Diese Anpassung MUSS über `PREPROCESS_CONTRAST` abschaltbar sein und ist
standardmäßig aktiv.

Die Kontrast-/Graustufenanpassung MUSS ausschließlich auf das Bild wirken, das an die
Texterkennung geht. Das Bild für die Texterkennung und die sichtbare Ebene MÜSSEN dieselbe
Geometrie haben: gleiche Abmessungen, gleiche Lage des Inhalts.

#### Scenario: Kontrastanpassung aktiv

- **WHEN** `PREPROCESS_CONTRAST` aktiv ist und eine farbige Seite verarbeitet wird
- **THEN** erhält die Texterkennung die Seite in Graustufen mit angehobenem Kontrast, und die
  sichtbare Ebene behält die Farben des Originals

#### Scenario: Kontrastanpassung abgeschaltet

- **WHEN** `PREPROCESS_CONTRAST` auf falsch steht
- **THEN** erhält die Texterkennung die Seite unverändert

#### Scenario: Gleiche Geometrie für Erkennung und Ansicht

- **WHEN** eine Seite verarbeitet wird
- **THEN** haben das Bild für die Texterkennung und die sichtbare Ebene dieselben Abmessungen,
  und der Inhalt liegt in beiden an derselben Stelle

#### Scenario: Früherer Schalter für die Schieflagenkorrektur gesetzt

- **WHEN** in der Umgebung noch `PREPROCESS_DESKEW` gesetzt ist, gleich mit welchem Wert
- **THEN** startet der Dienst normal, und der Wert hat keinen Einfluss auf die Verarbeitung

## MODIFIED Requirements

### Requirement: Die Seitenorientierung wird nicht lokal korrigiert

Der Dienst DARF Seiten nicht selbst drehen, weder um 90°, 180° oder 270° noch um einen kleinen
Winkel zur Schieflagenkorrektur. Die Bestimmung der Leserichtung liegt ausschließlich bei der
OCR-Engine. Die Seiten kommen bereits gerade an: Scanner und Erfassungs-App begradigen selbst,
digital erzeugte PDFs sind gerade.

#### Scenario: Auf dem Kopf stehende Seite

- **WHEN** eine um 180° gedrehte Seite verarbeitet wird
- **THEN** nimmt der Dienst keine eigene Drehung vor und überlässt die Orientierung der Engine

#### Scenario: Digital erzeugtes PDF mit unregelmäßigem Layout

- **WHEN** ein digital erzeugtes PDF verarbeitet wird, dessen Seite keinen rechteckigen
  Textblock bildet (z. B. ein E-Mail-Ausdruck mit Kopfzeilen, Logo und eingerückten Kurzzeilen)
- **THEN** erscheint die Seite im Ergebnis-PDF genauso gerade wie im Eingangsdokument

#### Scenario: Leicht schief eingegangene Seite

- **WHEN** eine Seite mit leichtem Schräglauf eingeht
- **THEN** wird sie mit diesem Schräglauf übernommen, und der Textlayer liegt dennoch über dem
  sichtbaren Text

### Requirement: Das Ergebnis ist ein durchsuchbares PDF mit unsichtbarem Textlayer

Der Dienst MUSS ein PDF erzeugen, das die Seite als sichtbare Ebene und den erkannten Text
als unsichtbare, an der Fundstelle positionierte Ebene enthält. Der Text MUSS markierbar und
durchsuchbar sein, ohne das Seitenbild zu überdecken.

Die sichtbare Ebene MUSS die Farben des Eingangsdokuments behalten. An ihr DARF keine
Bildaufbereitung vorgenommen werden.

#### Scenario: Ergebnis wird in einem PDF-Betrachter geöffnet

- **WHEN** ein veredeltes Dokument geöffnet wird
- **THEN** ist das Seitenbild unverändert sichtbar, und eine Volltextsuche findet den erkannten
  Text an der richtigen Seite

#### Scenario: Text wird markiert

- **WHEN** Text im Ergebnis-PDF markiert und kopiert wird
- **THEN** entspricht der kopierte Text dem erkannten Text an dieser Stelle

#### Scenario: Farbiges Eingangsdokument

- **WHEN** ein Dokument mit farbigen Inhalten (z. B. Stempel, Logo, Unterschrift in Blau)
  veredelt wird
- **THEN** zeigt das Ergebnis-PDF diese Inhalte in ihren ursprünglichen Farben

#### Scenario: Eingangsdokument in Graustufen

- **WHEN** ein Dokument veredelt wird, das bereits in Graustufen oder Schwarz-Weiß vorliegt
- **THEN** erscheint es im Ergebnis-PDF ebenso, ohne hinzugefügte Farbe

#### Scenario: Kontrastanpassung abgeschaltet

- **WHEN** `PREPROCESS_CONTRAST` auf falsch steht
- **THEN** sieht die sichtbare Ebene genauso aus wie bei aktiver Kontrastanpassung
