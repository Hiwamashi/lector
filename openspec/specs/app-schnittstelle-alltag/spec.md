# app-schnittstelle-alltag Specification

## Purpose
TBD - created by archiving change app-schnittstelle-alltag. Update Purpose after archive.

## Requirements

### Requirement: Die Schnittstelle nennt angemeldeten Clients die angebotenen Bereiche

Die Schnittstelle MUSS angemeldeten Clients einen Endpunkt anbieten, der nennt, welche Bereiche
der Server bereitstellt: Archiv und Dokumentansicht, Rechnungen, Empfänger, KI-Vorschlag für
Empfänger und SevDesk. Ein Bereich, der nicht angeboten wird, MUSS dort als nicht verfügbar
erscheinen, und seine Endpunkte MÜSSEN mit „nicht gefunden“ (404) antworten. Die offene
Selbstauskunft DARF diese Angaben NICHT enthalten.

#### Scenario: Rechnungen ausgeschaltet

- **WHEN** die Paperless-Integration für Rechnungen aus ist und ein angemeldeter Client die
  Bereiche abfragt
- **THEN** meldet die Antwort Rechnungen als nicht verfügbar, und die Rechnungsliste antwortet
  mit 404 und Fehlercode

#### Scenario: Ohne Anmeldung

- **WHEN** ein Client ohne gültige Sitzung die Bereiche abfragt
- **THEN** antwortet die Schnittstelle im Anmeldemodus mit 401

### Requirement: Das Archiv ist über die Schnittstelle durchsuchbar

Die Schnittstelle MUSS das Archiv mit denselben Möglichkeiten wie die Weboberfläche anbieten:
Suchbegriff, Korrespondent, Dokumenttyp, Tags (alle gewählten müssen gesetzt sein), Zeitraum,
Sortierung und Seite. Jeder Eintrag MUSS Paperless-ID, Titel, Ausstellungsdatum,
Korrespondent, Dokumenttyp und Tags mit Namen sowie die Kennung eines zugehörigen
Lector-Vorgangs liefern, falls es einen gibt. Die Antwort MUSS Gesamtzahl, Seite und
Seitenzahl nennen. Die Schnittstelle MUSS außerdem die Listen der Korrespondenten,
Dokumenttypen und Tags mit Kennung und Namen liefern. Unbekannte Filterwerte MÜSSEN wie im Web
als „kein Filter“ gelten.

#### Scenario: Suche mit Zeitraum

- **WHEN** die App nach „Versicherung“ bis 31.12.2023 sucht
- **THEN** liefert die Schnittstelle dieselben Treffer und dieselbe Gesamtzahl wie das Archiv im Web

#### Scenario: Unbekannter Korrespondent

- **WHEN** die App mit einer Korrespondenten-Kennung filtert, die es nicht gibt
- **THEN** liefert die Schnittstelle die ungefilterte Liste und nennt keinen Filter als aktiv

### Requirement: Die Dokumentansicht ist über die Schnittstelle abrufbar

Die Schnittstelle MUSS zu einem Paperless-Dokument dieselben Angaben liefern wie die
Dokumentansicht im Web: Titel, Korrespondent, Dokumenttyp, Ausstellungs- und Hinzufügedatum,
Tags, Archivnummer, Seitenzahl, Custom Fields mit Namen und Wert, Notizen mit Kennung,
Verfasser und Zeitpunkt, den Empfänger samt wählbaren Empfängern sowie, falls Lector das
Dokument als Rechnung führt, die Kennung der Rechnung. Für das Bearbeiten MUSS sie den
Änderungszeitpunkt aus Paperless mitliefern. Ein unbekanntes Dokument MUSS mit 404 beantwortet
werden.

#### Scenario: Dokument mit Rechnung

- **WHEN** die App ein Dokument abruft, das Lector als Rechnung führt
- **THEN** enthält die Antwort die Kennung der Rechnung, über die die App die Zahldaten lädt

### Requirement: Die Datei eines Dokuments ist über die Schnittstelle abrufbar

Die Schnittstelle MUSS die Vorschau eines Paperless-Dokuments ausliefern, mit denselben
Einschränkungen wie im Web: nur PDF und Bildformate, sonst eine Fehlerantwort. Sie MUSS
außerdem das Original eines Lector-Vorgangs ausliefern, solange es noch vorhanden ist. Die
Antwort MUSS den Inhaltstyp und einen Dateinamen nennen.

#### Scenario: PDF in der App anzeigen

- **WHEN** die App die Datei des Dokuments 1234 abruft
- **THEN** erhält sie das PDF mit Inhaltstyp `application/pdf`

#### Scenario: Original nicht mehr vorhanden

- **WHEN** das Original eines Vorgangs nach der Aufbewahrungsfrist gelöscht ist
- **THEN** antwortet die Schnittstelle mit 404 und einem eigenen Fehlercode

### Requirement: Metadaten sind über die Schnittstelle mit Konfliktschutz bearbeitbar

Die Schnittstelle MUSS das Bearbeiten von Titel, Ausstellungsdatum, Korrespondent,
Dokumenttyp, Tags und Archivnummer mit denselben Regeln wie im Web anbieten. Der Client MUSS
dabei den Stand, auf dem seine Änderung beruht, und den Änderungszeitpunkt mitsenden. Hat sich
das Dokument in Paperless inzwischen geändert, MUSS die Schnittstelle mit Konflikt (409)
antworten und den aktuellen Stand sowie die betroffenen Felder nennen. Unbekannte
Korrespondenten, Dokumenttypen oder Tags MUSS sie nur anlegen, wenn der Client das ausdrücklich
bestätigt; sonst MUSS sie mit 422 antworten und die neu anzulegenden Namen nennen. Fehler an
einzelnen Feldern MÜSSEN je Feld gemeldet werden. Bei Erfolg MUSS die Antwort den neuen Stand
der Dokumentansicht enthalten.

#### Scenario: Neuer Tag ohne Bestätigung

- **WHEN** die App einen Tag „Haushalt“ setzt, den es nicht gibt, ohne Bestätigung
- **THEN** antwortet die Schnittstelle mit 422, nennt „Haushalt“ als neu anzulegen und ändert nichts

#### Scenario: Konflikt

- **WHEN** das Dokument seit dem Abruf in Paperless geändert wurde und die App speichert
- **THEN** antwortet die Schnittstelle mit 409, dem aktuellen Stand und den Feldern, die die App
  geändert hat und die sich in Paperless ebenfalls geändert haben

### Requirement: Notizen und Löschen sind über die Schnittstelle möglich

Die Schnittstelle MUSS das Hinzufügen und Löschen von Notizen sowie das Verschieben eines
Dokuments in den Papierkorb von Paperless anbieten, mit denselben Folgen wie im Web,
einschließlich des Aufräumens von Lectors eigenen Bezügen nach dem Löschen. Eine leere Notiz
MUSS mit 422 abgelehnt werden. Verweigert Paperless den Zugriff, MUSS die Schnittstelle mit
403 und eigenem Fehlercode antworten.

#### Scenario: Dokument löschen

- **WHEN** die App ein Dokument löscht
- **THEN** liegt es im Papierkorb von Paperless, eine zugehörige Rechnung verschwindet aus der
  Rechnungsliste der Schnittstelle, und ein erneuter Abruf des Dokuments ergibt 404

### Requirement: Rechnungen sind über die Schnittstelle abrufbar und bezahlbar

Ist die Rechnungsfunktion aktiv, MUSS die Schnittstelle die Rechnungsliste mit Suchbegriff,
dem Filter „offen“ (nicht überwiesen) und Sortierung liefern, je Rechnung mit Kennung,
Paperless-ID, Titel, Korrespondent, Betrag, Währung, Datum, GiroCode-Stand, SevDesk-Stand und
„überwiesen“. Das Rechnungsdetail MUSS zusätzlich Empfänger der Zahlung, IBAN, BIC,
Verwendungszweck und, wenn die Zahldaten vollständig und gültig sind, den Inhalt des GiroCodes
als EPC-Text liefern. Die Schnittstelle MUSS das Korrigieren der Zahldaten sowie das Setzen und
Zurücknehmen von „überwiesen“ anbieten, mit denselben Prüfungen wie im Web.

#### Scenario: GiroCode in der App

- **WHEN** die App eine Rechnung mit gültiger IBAN und Betrag abruft
- **THEN** enthält die Antwort den EPC-Text, aus dem die App den QR-Code erzeugt

#### Scenario: Ungültige IBAN

- **WHEN** die App eine IBAN mit falscher Prüfziffer speichert
- **THEN** speichert die Schnittstelle sie wie das Web, meldet den GiroCode-Stand als
  fehlgeschlagen und liefert keinen EPC-Text

#### Scenario: Überwiesen

- **WHEN** die App eine Rechnung als überwiesen markiert
- **THEN** ist sie danach in der Liste mit dem Filter „offen“ nicht mehr enthalten

### Requirement: Empfänger sind über die Schnittstelle zuordenbar

Ist die Empfänger-Funktion aktiv, MUSS die Schnittstelle die Empfänger-Liste wie im Web
liefern (Suchbegriff, Filter „ohne Empfänger“, Seite), je Eintrag mit Paperless-ID, Titel,
Korrespondent, Datum, aktuellem Empfänger und einem vorliegenden Vorschlag. Sie MUSS das
Setzen und Entfernen des Empfängers eines Dokuments anbieten und, wenn der KI-Vorschlag aktiv
ist, einen Vorschlag für ein einzelnes Dokument anfordern lassen. Ein Empfänger, den es in
Paperless nicht als Auswahl gibt, MUSS mit 422 abgelehnt werden.

#### Scenario: Empfänger setzen

- **WHEN** die App beim Dokument 1234 den Empfänger „Familie“ setzt
- **THEN** trägt das Dokument in Paperless diesen Empfänger und die Antwort zeigt ihn

### Requirement: SevDesk-Export und Belegabgleich sind über die Schnittstelle möglich

Ist SevDesk aktiv, MUSS die Schnittstelle je Rechnung in Liste und Detail die Einstufung
(z. B. „IT-Consulting“ oder nicht), den Abgleichstand mit SevDesk, eine harte Export-Sperre mit
Grund und die Rückfragegründe liefern, wie die Weboberfläche sie zeigt. Das Detail MUSS die
offenen ähnlichen Belege mit Beleg-Kennung, Datum, Lieferant, Betrag, Ähnlichkeitswert und Link
zu SevDesk enthalten. Die Schnittstelle MUSS den Export einer einzelnen Rechnung anbieten:
Bestehen Rückfragegründe und hat der Client nicht bestätigt, DARF sie nichts exportieren und
MUSS die Gründe nennen; bei einer harten Sperre DARF sie auch mit Bestätigung nichts
exportieren. Das Ergebnis eines Exports (exportiert, gesperrt, Rückfrage nötig, fehlgeschlagen,
unklar, übersprungen) MUSS mit Meldung und gegebenenfalls Beleg-Kennung zurückkommen. Die
Schnittstelle MUSS das Bestätigen und Verwerfen eines offenen ähnlichen Belegs mit denselben
Folgen wie im Web anbieten und den Abzug der SevDesk-Belege anstoßen sowie seinen Stand
(letzter Erfolg, Fehler) liefern. Ohne aktives SevDesk MÜSSEN diese Endpunkte mit 404 antworten.

#### Scenario: Export mit Rückfrage

- **WHEN** die App eine Rechnung exportiert, für die ein ähnlicher Beleg in SevDesk existiert,
  ohne zu bestätigen
- **THEN** exportiert die Schnittstelle nichts und nennt den Rückfragegrund

#### Scenario: Export bestätigt

- **WHEN** die App denselben Export mit Bestätigung wiederholt
- **THEN** legt Lector den Beleg in SevDesk an und die Antwort nennt die Beleg-Kennung

#### Scenario: Harte Sperre

- **WHEN** die App eine Rechnung exportiert, die schon exportiert ist
- **THEN** exportiert die Schnittstelle auch mit Bestätigung nichts und nennt den Sperrgrund

#### Scenario: Ähnlichen Beleg bestätigen

- **WHEN** die App einen offenen ähnlichen Beleg als dieselbe Rechnung bestätigt
- **THEN** gilt die Rechnung danach als abgeglichen, wie nach derselben Entscheidung im Web

#### Scenario: Unbekannter Beleg

- **WHEN** die App über einen Beleg entscheidet, der kein offener ähnlicher Treffer der Rechnung ist
- **THEN** antwortet die Schnittstelle mit 404 und ändert nichts

### Requirement: Die Rechnungsliste der Schnittstelle ist blätterbar

Die Rechnungsliste MUSS die Parameter `limit` (1 bis 200, Standard 200) und `offset` (ab 0,
Standard 0) annehmen und begrenzen statt abweisen. Sie MUSS beide tatsächlich verwendeten Werte in
der Antwort nennen. Filter, Suche und Sortierung MÜSSEN vor dem Ausschnitt wirken. `truncated`
MUSS `true` sein, wenn hinter dem gelieferten Ausschnitt weitere Rechnungen folgen. Anfragen
ohne die neuen Parameter MÜSSEN dieselbe Antwort wie bisher erhalten.

#### Scenario: Zweite Seite offener Rechnungen

- **WHEN** 250 Rechnungen nicht überwiesen sind und die App `open=true&limit=200&offset=200` abfragt
- **THEN** enthält die Antwort die 50 ältesten offenen Rechnungen in derselben Sortierung wie die
  erste Seite und `truncated` ist `false`

#### Scenario: Unveränderter Aufruf

- **WHEN** ein Client die Rechnungsliste ohne `limit` und `offset` abfragt
- **THEN** erhält er höchstens 200 Rechnungen mit `offset` 0, wie vor dieser Änderung

#### Scenario: Werte außerhalb des Bereichs

- **WHEN** ein Client `limit=500&offset=-3` sendet
- **THEN** verwendet die Schnittstelle `limit` 200 und `offset` 0 und nennt diese Werte in der Antwort

### Requirement: Ein Vorgang nennt seinen Paperless-Bezug

Liste und Detail der Vorgänge MÜSSEN je Vorgang die Paperless-Kennung des abgelegten Dokuments
(`paperless_id`, sonst `null`) und den Stand der Verknüpfung (`paperless_link`: `pending`,
`linked`, `linked_by_name`, `not_found`, `missing` oder `null`) liefern. Die neuen Felder
MÜSSEN die bisherigen ergänzen, ohne eines zu ändern oder zu entfernen.

#### Scenario: Verknüpfter Vorgang

- **WHEN** ein abgeschlossener Vorgang über die Prüfsumme mit Paperless-Dokument 1234 verknüpft ist
- **THEN** nennt das Detail `paperless_id` 1234 und `paperless_link` `linked`

#### Scenario: Laufender Vorgang

- **WHEN** ein Vorgang noch verarbeitet wird
- **THEN** sind `paperless_id` und `paperless_link` `null`
