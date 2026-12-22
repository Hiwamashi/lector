## MODIFIED Requirements

### Requirement: Neue Stammdaten beim Bearbeiten anlegen

Im Bearbeiten-Modus MUSS der Nutzer für Korrespondent, Dokumenttyp und Tags einen vorhandenen
Eintrag wählen oder einen neuen Namen eingeben können. Gibt es den Namen ohne Rücksicht auf
Groß- und Kleinschreibung schon, MUSS Lector den vorhandenen Eintrag verwenden. Sonst MUSS Lector
den Eintrag beim Speichern in Paperless anlegen, und zwar ohne automatische Zuordnung. Die
Ansicht MUSS vor dem Speichern erkennbar machen, welche Einträge neu angelegt werden. Umbenennen
und Löschen von Stammdaten sowie das Zusammenführen von Tags und Dokumenttypen DARF Lector NICHT
anbieten. Das Zusammenführen von Korrespondenten regelt `korrespondenten-zusammenfuehren`.

#### Scenario: Neuer Korrespondent

- **WHEN** der Nutzer als Korrespondent „Stadtwerke Kiel“ eingibt, den es in Paperless nicht
  gibt, und speichert
- **THEN** legt Lector den Korrespondenten „Stadtwerke Kiel“ mit Zuordnung „Keine“ an und ordnet
  ihn dem Dokument zu

#### Scenario: Vorhandener Name in anderer Schreibweise

- **WHEN** der Nutzer als Tag „steuer“ eingibt und es das Tag „Steuer“ gibt
- **THEN** verwendet Lector das vorhandene Tag „Steuer“ und legt kein neues an

#### Scenario: Neue Einträge sind erkennbar

- **WHEN** der Nutzer einen Namen eingibt, den es noch nicht gibt
- **THEN** kennzeichnet die Ansicht ihn vor dem Speichern als neu

#### Scenario: Anlegen schlägt fehl

- **WHEN** Paperless das Anlegen eines neuen Tags ablehnt
- **THEN** ändert Lector das Dokument nicht und zeigt den Fehler samt den Eingaben

#### Scenario: Kein Umbenennen im Bearbeiten-Modus

- **WHEN** der Nutzer ein Dokument bearbeitet
- **THEN** bietet die Ansicht kein Umbenennen oder Löschen von Korrespondenten, Dokumenttypen oder
  Tags an
