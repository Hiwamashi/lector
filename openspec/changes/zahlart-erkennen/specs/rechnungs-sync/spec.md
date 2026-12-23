## MODIFIED Requirements

### Requirement: Der Sync schreibt nur geänderte Rechnungen

Beim regelmäßigen Abgleich MUSS der Dienst eine Rechnung nur dann in seiner Datenbank
schreiben, wenn sie neu ist oder sich mindestens eine ihrer aus Paperless übernommenen Angaben
geändert hat: Titel, Korrespondent, Rechnungsdatum, Empfänger, Beleg-Vermerk, Zahlart oder
Fälligkeitsdatum. Eine unveränderte Rechnung DARF weder geschrieben werden noch ein Live-Signal
an offene Ansichten auslösen. Angaben, die in Paperless nicht auflösbar sind (fehlendes Feld),
gelten als unverändert.

#### Scenario: Nichts geändert

- **WHEN** ein Sync-Lauf alle Rechnungen unverändert vorfindet
- **THEN** bleibt die Rechnungstabelle unverändert und keine geöffnete Rechnungsansicht wird
  neu geladen

#### Scenario: Titel geändert

- **WHEN** der Titel einer Rechnung in Paperless geändert wurde
- **THEN** zeigt Lector nach dem nächsten Lauf den neuen Titel, und nur diese Rechnung erhält
  ein Live-Signal

#### Scenario: Neue Rechnung

- **WHEN** in Paperless eine neue Rechnung hinzugekommen ist
- **THEN** legt der nächste Lauf sie in Lector an, wie bisher mit Zahldaten-Auslese und
  zusätzlich mit Erkennung von Zahlart und Fälligkeit

#### Scenario: Zahlart in Paperless geändert

- **WHEN** die Zahlart einer Rechnung in Paperless geändert wurde
- **THEN** übernimmt der nächste Lauf den neuen Wert, und nur diese Rechnung erhält ein
  Live-Signal
