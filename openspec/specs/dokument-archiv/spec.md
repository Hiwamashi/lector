# dokument-archiv Specification

## Purpose
Macht alle Paperless-Dokumente in Lector auffindbar, damit man im Alltag für Suchen und
Nachschlagen nicht mehr nach Paperless wechseln muss.

## Requirements

### Requirement: Das Archiv listet alle lesbaren Paperless-Dokumente

Ist eine Paperless-Anbindung konfiguriert, MUSS Lector einen Bereich „Archiv“ anbieten, der alle
Paperless-Dokumente auflistet, die Lectors Zugang lesen darf, unabhängig davon, ob sie aus einem
Lector-Vorgang stammen. Jeder Eintrag MUSS Titel, Korrespondent, Dokumenttyp, Tags und
Ausstellungsdatum mit Namen zeigen. Ohne Paperless-Anbindung DARF es den Bereich nicht geben.

#### Scenario: Dokument aus der Mail-Abholung von Paperless

- **WHEN** Paperless ein Dokument enthält, das nie durch Lector lief
- **THEN** erscheint es im Archiv mit Titel, Korrespondent, Dokumenttyp, Tags und Datum

#### Scenario: Keine Paperless-Anbindung

- **WHEN** keine Paperless-Adresse oder kein Zugangsschlüssel konfiguriert ist
- **THEN** zeigt die Navigation kein Archiv, und seine Adresse antwortet mit „nicht gefunden“

### Requirement: Das Archiv lässt sich durchsuchen und filtern

Das Archiv MUSS eine Volltextsuche über Titel und Inhalt anbieten sowie Filter nach Korrespondent,
Dokumenttyp, Tags (alle gewählten müssen gesetzt sein) und Zeitraum des Ausstellungsdatums. Suche
und Filter MÜSSEN sich kombinieren lassen. Die Auswahl für Korrespondent, Dokumenttyp und Tags MUSS
die in Paperless vorhandenen Einträge mit Namen anbieten.

#### Scenario: Suche mit Filter

- **WHEN** der Nutzer nach „Kündigung“ sucht und den Korrespondenten „Telekom“ wählt
- **THEN** zeigt das Archiv nur Dokumente der Telekom, deren Titel oder Inhalt „Kündigung“ enthält

#### Scenario: Zwei Tags

- **WHEN** der Nutzer die Tags „Versicherung“ und „Auto“ wählt
- **THEN** zeigt das Archiv nur Dokumente, die beide Tags tragen

#### Scenario: Keine Treffer

- **WHEN** Suche und Filter kein Dokument ergeben
- **THEN** zeigt das Archiv einen Hinweis „Keine Dokumente gefunden“ und einen Weg, die Filter
  zurückzusetzen

### Requirement: Das Archiv ist sortierbar und seitenweise

Das Archiv MUSS nach Ausstellungsdatum (Standard: neueste zuerst), Hinzufügedatum und Titel
sortierbar sein. Es MUSS die Dokumente seitenweise laden und die Gesamtzahl der Treffer nennen.
Suche, Filter, Sortierung und Seite MÜSSEN in der Adresse stehen, sodass Neuladen und ein geteilter
Link denselben Stand zeigen.

#### Scenario: Seitenweise

- **WHEN** das Archiv mehr Treffer hat, als eine Seite fasst
- **THEN** zeigt es die erste Seite, die Gesamtzahl und einen Weg zur nächsten Seite

#### Scenario: Geteilter Link

- **WHEN** der Nutzer einen Link mit Suche, Filter und Seite öffnet
- **THEN** zeigt das Archiv genau diesen Stand

### Requirement: Ein Archiv-Eintrag zeigt seine Herkunft aus Lector

Stammt ein Dokument aus einem Lector-Vorgang, MUSS der Eintrag das erkennen lassen und zum Vorgang
führen. Dokumente ohne Lector-Vorgang DÜRFEN keinen solchen Hinweis tragen.

#### Scenario: Gescanntes Dokument

- **WHEN** ein Dokument im Archiv aus einem Lector-Vorgang stammt
- **THEN** trägt der Eintrag einen Hinweis auf den Vorgang, und dieser führt zur Vorgangsansicht

### Requirement: Ist Paperless nicht erreichbar, meldet das Archiv das verständlich

Kann Lector Paperless beim Laden des Archivs nicht erreichen, MUSS das Archiv einen verständlichen
Hinweis zeigen statt eines Fehlers ohne Erklärung. Die übrigen Bereiche von Lector MÜSSEN
bedienbar bleiben.

#### Scenario: Paperless antwortet nicht

- **WHEN** der Nutzer das Archiv öffnet, während Paperless nicht erreichbar ist
- **THEN** zeigt das Archiv „Paperless ist nicht erreichbar“, und der Eingang bleibt nutzbar
