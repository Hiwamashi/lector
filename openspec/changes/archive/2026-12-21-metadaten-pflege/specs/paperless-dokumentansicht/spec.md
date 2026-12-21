## MODIFIED Requirements

### Requirement: Die Ansicht ist lesend bis auf Lectors eigene Angaben

Die Ansicht MUSS sich lesend öffnen. Titel, Ausstellungsdatum, Korrespondent, Dokumenttyp, Tags,
Archivnummer und Notizen DÜRFEN nur über den Bearbeiten-Modus und die Notiz-Bedienelemente aus
`metadaten-pflege` änderbar sein. Custom Fields DÜRFEN NICHT bearbeitbar angeboten werden, mit
Ausnahme der Angaben, die Lector bereits vor `metadaten-pflege` bearbeiten konnte: Empfänger,
Rechnungsdaten (Betrag, IBAN, Verwendungszweck, „überwiesen“) und SevDesk-Export. Diese Angaben
MÜSSEN in der Ansicht mit denselben Regeln und Rückfragen bearbeitbar sein wie bisher.
Rechnungsangaben MÜSSEN nur bei Dokumenten erscheinen, die Lector als Rechnung führt.

#### Scenario: Empfänger aus der Ansicht setzen

- **WHEN** der Nutzer in der Ansicht eines Dokuments den Empfänger auf „Familie“ setzt
- **THEN** trägt das Paperless-Dokument danach diesen Empfänger und die Ansicht zeigt ihn

#### Scenario: Tags sind nur sichtbar

- **WHEN** der Nutzer die Tags eines Dokuments in der lesenden Ansicht betrachtet
- **THEN** gibt es dort kein Bedienelement, das Tags direkt ändert; geändert werden sie nur
  über „Bearbeiten“

#### Scenario: Kein Rechnungsbereich bei Nicht-Rechnungen

- **WHEN** der Nutzer ein Dokument öffnet, das Lector nicht als Rechnung führt
- **THEN** zeigt die Ansicht keinen Rechnungsbereich, wohl aber den Empfänger

#### Scenario: Custom Fields bleiben lesend

- **WHEN** der Nutzer den Bearbeiten-Modus öffnet
- **THEN** sind Custom Fields außer Lectors eigenen Angaben dort nicht änderbar

### Requirement: Aktionen in der Seitenleiste wirken ohne Neuladen

Ändert der Nutzer in der Seitenleiste eine Angabe (Lector-Angaben, Metadaten oder Notizen), MUSS
die Seitenleiste danach den neuen Stand zeigen, ohne dass die ganze Seite neu lädt, und die
zugehörige Zeile der Liste MUSS den neuen Stand ebenfalls zeigen. Löscht der Nutzer das
Dokument, MUSS sich die Seitenleiste schließen und die Zeile aus der Liste verschwinden. Schlägt
die Aktion fehl, MUSS die Seitenleiste den Fehler zeigen und die bisherigen Werte behalten.

#### Scenario: Überwiesen markieren

- **WHEN** der Nutzer in der Seitenleiste eine Rechnung als überwiesen markiert
- **THEN** zeigt die Seitenleiste „überwiesen“ und die Zeile in der Rechnungsliste ebenfalls,
  ohne dass die Seite neu lädt

#### Scenario: Paperless lehnt ab

- **WHEN** Paperless das Setzen des Empfängers ablehnt
- **THEN** zeigt die Seitenleiste den Fehler und den bisherigen Empfänger

#### Scenario: Titel im Archiv ändern

- **WHEN** der Nutzer in der Seitenleiste des Archivs den Titel ändert und speichert
- **THEN** zeigen Seitenleiste und Archivzeile den neuen Titel, ohne dass die Seite neu lädt
