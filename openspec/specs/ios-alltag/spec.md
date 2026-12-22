# ios-alltag Specification

## Purpose
Die Alltagsbereiche der iOS-App: Archiv, Dokumentansicht und Pflege, Rechnungen mit GiroCode,
SevDesk-Export und Belegabgleich sowie Empfänger. Damit braucht man unterwegs neben der App
weder die Weboberfläche noch Paperless.

## Requirements

### Requirement: Die App zeigt die Bereiche, die der Dienst anbietet

Nach der Anmeldung MUSS die App die angebotenen Bereiche beim Dienst erfragen. Sie MUSS Reiter für
Eingang, Archiv, Rechnungen und Empfänger zeigen, wobei Archiv, Rechnungen und Empfänger nur
erscheinen, wenn der Dienst den jeweiligen Bereich anbietet. Der Eingang MUSS immer erscheinen.
Kann die App die Bereiche nicht erfragen, MUSS sie den Eingang zeigen und die Abfrage bei der
nächsten Rückkehr in den Vordergrund wiederholen. Funktionen, die an einem abgeschalteten Bereich
hängen (KI-Vorschlag, SevDesk), MÜSSEN ausgeblendet sein.

#### Scenario: Alle Bereiche eingerichtet

- **WHEN** der Dienst Archiv, Rechnungen, Empfänger und SevDesk anbietet
- **THEN** zeigt die App vier Reiter, und das Rechnungsdetail enthält den SevDesk-Abschnitt

#### Scenario: Paperless-Integration abgeschaltet

- **WHEN** der Dienst keinen der Bereiche anbietet
- **THEN** zeigt die App nur den Eingang, wie vor dieser Änderung

#### Scenario: Dienst beim Start nicht erreichbar

- **WHEN** die Abfrage der Bereiche ohne Netz scheitert
- **THEN** zeigt die App den Eingang mit dem Hinweis auf die fehlende Verbindung und fragt beim
  nächsten Wechsel in den Vordergrund erneut

### Requirement: Das Archiv ist in der App durchsuchbar

Der Reiter Archiv MUSS die Paperless-Dokumente mit Titel, Korrespondent, Dokumenttyp, Datum und
Tags auflisten. Er MUSS Volltextsuche, Filter nach Korrespondent, Dokumenttyp, Tags und Zeitraum
sowie die Sortierungen des Webs anbieten. Beim Erreichen des Listenendes MUSS er die nächste Seite
nachladen und die Gesamtzahl der Treffer nennen. Gesetzte Filter MÜSSEN sichtbar und mit einem
Schritt zurücksetzbar sein.

#### Scenario: Suche mit Filter

- **WHEN** die Person „Versicherung“ sucht und den Zeitraum bis 31.12.2023 setzt
- **THEN** zeigt die App dieselbe Trefferzahl wie das Archiv im Web mit denselben Angaben

#### Scenario: Blättern

- **WHEN** die Person ans Ende der ersten Seite scrollt und es weitere Seiten gibt
- **THEN** lädt die App die nächste Seite und hängt sie an, ohne die bisherigen Zeilen zu verlieren

#### Scenario: Paperless nicht erreichbar

- **WHEN** der Dienst `paperless_unavailable` meldet
- **THEN** zeigt die App „Paperless ist derzeit nicht erreichbar.“ mit der Möglichkeit, es erneut
  zu versuchen

### Requirement: Die Dokumentansicht zeigt Dokument und Datei

Die Dokumentansicht MUSS Titel, Korrespondent, Dokumenttyp, Datum, Hinzugefügt-Datum,
Archivnummer, Seitenzahl, Tags, Zusatzfelder, Empfänger und Notizen mit Verfasser und Zeitpunkt
zeigen. Sie MUSS die Datei des Dokuments in einem Betrachter öffnen, aus dem heraus die Person sie
über das Teilen-Menü weitergeben kann. Ist das Dokument eine Rechnung in Lector oder gehört es zu
einem Vorgang, MUSS die Ansicht dorthin verlinken. Die geladene Datei DARF NUR für die Dauer der
Anzeige auf dem Gerät liegen.

#### Scenario: Rechnung aus dem Archiv öffnen

- **WHEN** die Person im Archiv ein Dokument öffnet, das in Lector eine Rechnung ist
- **THEN** zeigt die Ansicht einen Verweis auf das Rechnungsdetail mit GiroCode

#### Scenario: Datei ansehen

- **WHEN** die Person die Datei eines PDF-Dokuments öffnet
- **THEN** zeigt die App das PDF zum Blättern und Zoomen und bietet das Teilen-Menü an

#### Scenario: Datei geschlossen

- **WHEN** die Person den Betrachter schließt
- **THEN** ist die geladene Datei vom Gerät entfernt

### Requirement: Metadaten sind in der App mit Konfliktschutz bearbeitbar

Die App MUSS Titel, Datum, Korrespondent, Dokumenttyp, Tags und Archivnummer bearbeitbar machen.
Korrespondent, Dokumenttyp und Tags MÜSSEN aus den vorhandenen Stammdaten mit Suche wählbar sein,
und ein noch unbekannter Name MUSS als neu gekennzeichnet eingebbar sein. Die App MUSS nur
geänderte Felder senden, zusammen mit dem geladenen Stand und dem Änderungszeitpunkt. Verlangt der
Dienst eine Bestätigung neuer Stammdaten, MUSS die App die Namen nennen und erst nach Zustimmung
erneut senden. Meldet der Dienst einen Konflikt, MUSS die App darauf hinweisen und den neuen Stand
von Paperless übernehmen. Die eigenen Änderungen MUSS sie dabei behalten, damit die Person bewusst
erneut speichern kann. Feldfehler MÜSSEN am jeweiligen Feld erscheinen.

#### Scenario: Neuer Korrespondent

- **WHEN** die Person einen Korrespondenten eingibt, den es noch nicht gibt, und speichert
- **THEN** fragt die App „Neu anlegen: <Name>?“ und legt ihn erst nach Bestätigung an

#### Scenario: Gleichzeitig in Paperless geändert

- **WHEN** jemand den Titel in Paperless ändert, während die Person in der App das Datum bearbeitet,
  und die Person speichert
- **THEN** meldet die App den Konflikt, zeigt den neuen Titel und behält das geänderte Datum, bis
  die Person erneut speichert

#### Scenario: Archivnummer vergeben

- **WHEN** die Person eine Archivnummer einträgt, die ein anderes Dokument bereits trägt
- **THEN** zeigt die App die Meldung des Dienstes am Feld Archivnummer und speichert nichts

### Requirement: Notizen und Löschen sind in der App möglich

Die App MUSS das Anlegen und Löschen von Notizen anbieten. Ein Dokument MUSS sie erst nach einer
Rückfrage löschen, die Titel und die Folge (Papierkorb von Paperless, Lector vergisst Rechnung und
Empfänger-Zuordnung) nennt. Nach dem Löschen MUSS die App zur Liste zurückkehren und das Dokument
dort entfernen.

#### Scenario: Notiz löschen

- **WHEN** die Person eine Notiz löscht und bestätigt
- **THEN** verschwindet die Notiz aus der Ansicht und in Paperless

#### Scenario: Dokument löschen

- **WHEN** die Person ein Dokument löscht und die Rückfrage bestätigt
- **THEN** kehrt die App zur Liste zurück, die das Dokument nicht mehr enthält

### Requirement: Rechnungen sind in der App mit GiroCode bezahlbar

Der Reiter Rechnungen MUSS die Rechnungen mit Titel, Korrespondent, Betrag, Datum, GiroCode-Stand
und „überwiesen“ auflisten. Er MUSS Suche, den Filter „offen“ (vorausgewählt) und Sortierung
anbieten und beim Erreichen des Listenendes weitere Rechnungen nachladen, bis keine mehr folgen. Das
Detail MUSS aus dem EPC-Text einen GiroCode (QR, Fehlerkorrektur M) erzeugen und Empfänger, IBAN,
BIC, Betrag und Verwendungszweck einzeln kopierbar zeigen. Fehlt der EPC-Text, MUSS es den Grund
aus dem GiroCode-Stand nennen. Die Person MUSS die Zahldaten korrigieren und „überwiesen“ setzen
und zurücknehmen können.

#### Scenario: Mehr als 200 offene Rechnungen

- **WHEN** 250 Rechnungen offen sind und die Person in der Liste ans Ende scrollt
- **THEN** lädt die App die übrigen 50 nach

#### Scenario: Mit Banking-App bezahlen

- **WHEN** die Person eine Rechnung mit gültigen Zahldaten öffnet
- **THEN** zeigt die App einen GiroCode, den eine Banking-App auf einem zweiten Gerät einlesen kann

#### Scenario: Als überwiesen markieren

- **WHEN** die Person im Detail „überwiesen“ setzt und der Filter „offen“ aktiv ist
- **THEN** verschwindet die Rechnung aus der Liste

#### Scenario: IBAN korrigieren

- **WHEN** die Person eine IBAN mit falscher Prüfziffer speichert
- **THEN** speichert die App sie und zeigt statt des GiroCodes den Hinweis, dass die Zahldaten
  ungültig sind

### Requirement: SevDesk-Export und Belegabgleich sind in der App möglich

Ist SevDesk eingerichtet, MUSS das Rechnungsdetail SevDesk-Stand, Einstufung, Abgleich und Sperren
zeigen. Es MUSS den Export anbieten: Bei Rückfragegründen MUSS die App sie nennen und erst nach
Bestätigung erneut exportieren. Eine harte Sperre MUSS sie mit Gründen anzeigen. Einen unklaren
Ausgang MUSS sie als solchen kennzeichnen, ohne einen erneuten Export anzubieten. Ähnliche Belege
MÜSSEN mit Datum, Lieferant, Betrag und Übereinstimmung erscheinen und einzeln bestätigt oder
verworfen werden können. Die App MUSS den Stand des letzten Belegabzugs zeigen und einen neuen
Abruf anbieten.

#### Scenario: Export mit Rückfrage

- **WHEN** der Export einer Rechnung Rückfragegründe meldet
- **THEN** nennt die App die Gründe und exportiert erst, wenn die Person bestätigt

#### Scenario: Ausgang unklar

- **WHEN** der Export mit `uncertain` endet
- **THEN** kennzeichnet die App den Stand als unklar und bietet keinen erneuten Export an

#### Scenario: Ähnlichen Beleg bestätigen

- **WHEN** die Person einen ähnlichen Beleg als Treffer bestätigt
- **THEN** zeigt das Detail die Rechnung als in SevDesk vorhanden

### Requirement: Empfänger sind in der App zuordenbar

Ist die Empfänger-Funktion aktiv, MUSS der Reiter Empfänger die Dokumente mit Titel,
Korrespondent, Datum, aktuellem Empfänger und zwischengespeichertem KI-Vorschlag auflisten, mit
Suche, Filter „ohne Empfänger“ und Blättern. Die Person MUSS den Empfänger aus den Optionen von
Paperless wählen oder entfernen können. Ist der KI-Vorschlag eingerichtet, MUSS sie einen Vorschlag
anfordern und mit einem Schritt übernehmen können. Die App MUSS dabei Sicherheit und Begründung
zeigen.

#### Scenario: Vorschlag übernehmen

- **WHEN** zu einem Dokument ein Vorschlag mit Begründung vorliegt und die Person ihn übernimmt
- **THEN** ist der Empfänger in Paperless gesetzt und die Zeile zeigt ihn als aktuellen Empfänger

#### Scenario: Ohne Empfängerfeld

- **WHEN** das Empfängerfeld in Paperless nicht existiert
- **THEN** zeigt die App einen Hinweis statt der Auswahl

### Requirement: Der Vorgang führt zum abgelegten Dokument

Das Detail eines Vorgangs im Eingang MUSS zur Dokumentansicht verlinken, wenn der Vorgang mit
einem Paperless-Dokument verknüpft ist und das Archiv angeboten wird. Sonst MUSS es das lokale
Original anbieten, solange es vorhanden ist. Den Stand der Verknüpfung MUSS es wie im Web benennen.

#### Scenario: Verknüpfter Vorgang

- **WHEN** die Person einen fertigen, verknüpften Vorgang öffnet
- **THEN** führt „In Paperless ansehen“ zur Dokumentansicht des abgelegten Dokuments

#### Scenario: Original nicht mehr vorhanden

- **WHEN** der Vorgang nicht verknüpft ist und das Original bereits gelöscht wurde
- **THEN** meldet die App „Das Original ist nicht mehr vorhanden.“

### Requirement: Offene Ansichten aktualisieren sich von selbst

Solange die App sichtbar ist, MUSS sie neben Vorgängen auch geänderte Paperless-Dokumente,
Rechnungen und Empfänger aus dem Ereignisstrom erkennen. Sie MUSS eine offene Dokumentansicht,
Rechnung oder Liste mit dem betroffenen Eintrag neu laden. Ein Formular mit ungespeicherten
Änderungen DARF sie dabei NICHT überschreiben; stattdessen MUSS sie auf den geänderten Stand
hinweisen.

#### Scenario: Im Web bezahlt

- **WHEN** die Person eine Rechnung im Web als überwiesen markiert, während das Detail in der App
  offen ist
- **THEN** zeigt die App die Rechnung kurz darauf als überwiesen

#### Scenario: Während der Bearbeitung geändert

- **WHEN** das Dokument über Lector geändert wird, während die Person in der App ein Feld bearbeitet
- **THEN** bleibt die Eingabe erhalten und die App weist darauf hin, dass sich das Dokument geändert hat
