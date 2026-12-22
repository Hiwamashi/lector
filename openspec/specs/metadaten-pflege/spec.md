# metadaten-pflege Specification

## Purpose
TBD - created by archiving change metadaten-pflege. Update Purpose after archive.

## Requirements

### Requirement: Metadaten eines Paperless-Dokuments in Lector bearbeiten

Ist eine Paperless-Anbindung konfiguriert, MUSS die Dokumentansicht einen Bearbeiten-Modus
anbieten, in dem Titel, Ausstellungsdatum, Korrespondent, Dokumenttyp, Tags und Archivnummer
(ASN) geändert werden können. Beim Speichern MUSS Lector nur die Felder an Paperless übertragen,
die sich gegenüber dem beim Öffnen gezeigten Stand geändert haben. Korrespondent und Dokumenttyp
MÜSSEN sich leeren lassen. Ein leerer Titel MUSS abgelehnt werden, ebenso eine Archivnummer, die
keine nicht-negative ganze Zahl ist. Nach dem Speichern MUSS die Ansicht den Stand zeigen, den
Paperless zurückmeldet.

#### Scenario: Titel und Tags ändern

- **WHEN** der Nutzer beim Dokument 1234 den Titel auf „Stromrechnung Mai“ setzt, das Tag
  „Steuer“ hinzufügt und speichert
- **THEN** trägt das Dokument in Paperless diesen Titel und das zusätzliche Tag, alle anderen
  Angaben bleiben unverändert, und die Ansicht zeigt den neuen Stand

#### Scenario: Korrespondent entfernen

- **WHEN** der Nutzer den Korrespondenten auf „— kein —“ setzt und speichert
- **THEN** hat das Dokument in Paperless keinen Korrespondenten mehr

#### Scenario: Ungültige Eingabe

- **WHEN** der Nutzer den Titel leert oder als Archivnummer „abc“ einträgt und speichert
- **THEN** speichert Lector nichts, zeigt den Fehler am Feld und behält die übrigen Eingaben

#### Scenario: Archivnummer schon vergeben

- **WHEN** Paperless das Speichern ablehnt, weil die Archivnummer bereits vergeben ist
- **THEN** zeigt Lector die Meldung am Feld Archivnummer und behält die Eingaben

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

### Requirement: Konflikte mit Änderungen in Paperless werden erkannt

Der Bearbeiten-Modus MUSS den Änderungszeitpunkt des Dokuments mitführen, den Paperless beim
Öffnen gemeldet hat. Unmittelbar vor dem Speichern MUSS Lector das Dokument erneut lesen. Weicht
der Änderungszeitpunkt ab, DARF Lector NICHT speichern. Lector MUSS dann melden, dass das Dokument
inzwischen geändert wurde, den aktuellen Stand zeigen und die Eingaben des Nutzers zum erneuten
Speichern anbieten.

#### Scenario: In Paperless parallel geändert

- **WHEN** der Nutzer das Formular öffnet, jemand danach in Paperless den Titel ändert und der
  Nutzer dann speichert
- **THEN** speichert Lector nicht, meldet den Konflikt und zeigt den neuen Titel aus Paperless
  neben der Eingabe des Nutzers

### Requirement: Notizen hinzufügen und löschen

Die Dokumentansicht MUSS das Hinzufügen einer Notiz und das Löschen einer vorhandenen Notiz
anbieten. Leere Notizen MÜSSEN abgelehnt werden. Das Löschen einer Notiz MUSS eine Rückfrage
verlangen.

#### Scenario: Notiz hinzufügen

- **WHEN** der Nutzer die Notiz „Bezahlt per Lastschrift“ hinzufügt
- **THEN** erscheint sie in Paperless und in der Ansicht mit Zeitpunkt

#### Scenario: Notiz löschen

- **WHEN** der Nutzer eine Notiz löscht und die Rückfrage bestätigt
- **THEN** ist die Notiz in Paperless und in der Ansicht entfernt

### Requirement: Dokumente aus Lector löschen

Die Dokumentansicht MUSS das Löschen des Dokuments anbieten. Vor dem Löschen MUSS eine Rückfrage
mit dem Titel des Dokuments erscheinen, und der Hinweis MUSS sagen, dass das Dokument in den
Papierkorb von Paperless wandert. Nach dem Löschen MUSS Lector seine eigenen Bezüge auf das
Dokument aufräumen. Eine Rechnung zu diesem Dokument MUSS aus der Rechnungsliste verschwinden.
Ein zwischengespeicherter Empfänger MUSS entfernt werden. Ein Vorgang, der auf das Dokument
verweist, MUSS als „in Paperless gelöscht“ erkennbar sein. Dieser Vorgang DARF eine erneute
Verarbeitung derselben Datei NICHT als Dublette verhindern.

#### Scenario: Fehlscan löschen

- **WHEN** der Nutzer in der Seitenleiste des Archivs „Löschen“ wählt und die Rückfrage bestätigt
- **THEN** liegt das Dokument im Papierkorb von Paperless, die Seitenleiste schließt sich und
  der Eintrag verschwindet aus der Liste

#### Scenario: Abbrechen

- **WHEN** der Nutzer die Rückfrage abbricht
- **THEN** bleibt das Dokument unverändert

#### Scenario: Gelöschte Rechnung

- **WHEN** der Nutzer ein Dokument löscht, das Lector als Rechnung führt
- **THEN** erscheint es nicht mehr in der Rechnungsliste

#### Scenario: Erneuter Scan nach dem Löschen

- **WHEN** ein Dokument gelöscht wurde, das aus einem Lector-Vorgang stammt, und dieselbe Datei
  erneut in den Eingangsordner gelegt wird
- **THEN** verarbeitet Lector sie neu und überspringt sie nicht als Dublette

#### Scenario: Paperless nicht erreichbar

- **WHEN** Paperless beim Löschen nicht antwortet
- **THEN** meldet Lector, dass nichts gelöscht wurde, und lässt seine eigenen Bezüge unverändert
