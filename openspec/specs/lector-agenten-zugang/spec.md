# lector-agenten-zugang Specification

## Purpose
Gibt Agenten (etwa in Paperclip) über einen MCP-Endpunkt abgestuften Zugriff auf Lectors eigene Abläufe rund um Rechnungen: lesen, pflegen und nach sevDesk exportieren. Die Tokens gibt nur der Betreiber aus; es gelten dieselben Prüfungen wie in der Oberfläche, und jeder ändernde Aufruf wird protokolliert.

## Requirements

### Requirement: Der Agentenzugang ist abschaltbar

Lector MUSS den Agentenzugang nur anbieten, wenn `FEATURE_AGENT_MCP=true` gesetzt ist. Ist er aus, MÜSSEN `/mcp` und die Seite der Agenten-Zugänge mit 404 antworten. Der Endpunkt MUSS in jedem Zugangsmodus ein Token verlangen, auch bei `AUTH_MODE=none`.

#### Scenario: Schalter aus

- **WHEN** `FEATURE_AGENT_MCP` nicht gesetzt ist und jemand `/mcp` aufruft
- **THEN** antwortet Lector mit 404

#### Scenario: Modus ohne Anmeldung

- **WHEN** `AUTH_MODE=none` gilt, der Agentenzugang an ist und jemand `/mcp` ohne Token aufruft
- **THEN** antwortet Lector mit 401

### Requirement: Agenten-Tokens anlegen

Der Betreiber MUSS in der Oberfläche Agenten-Tokens anlegen können, mit Name, Stufe (0 bis 2) und Gültigkeit (30, 90, 365 Tage oder unbegrenzt; Vorgabe 90 Tage). Der Name MUSS unter den aktiven Tokens eindeutig sein. Den Wert MUSS Lector genau einmal direkt nach dem Anlegen anzeigen. Gespeichert MÜSSEN nur ein Hash und ein kurzes Präfix zur Wiedererkennung werden. Das Anlegen MUSS bestätigt werden und mit dem Namen des Betreibers protokolliert werden.

#### Scenario: Token anlegen

- **WHEN** der Betreiber „frieda-finanzen“ mit Stufe 1 und 90 Tagen anlegt und bestätigt
- **THEN** zeigt Lector den Wert einmal mit Kopier-Schaltfläche, und die Liste führt den Zugang mit Präfix, Stufe und Ablaufdatum

#### Scenario: Wert später ansehen

- **WHEN** der Betreiber die Seite nach dem Anlegen neu lädt
- **THEN** ist der Wert nirgends mehr sichtbar, nur das Präfix

#### Scenario: Name schon vergeben

- **WHEN** der Betreiber einen Namen wählt, den ein aktives Token schon trägt
- **THEN** entsteht kein Token, und die Meldung nennt den Grund

#### Scenario: Unbegrenzt gültig

- **WHEN** der Betreiber „unbegrenzt“ wählt
- **THEN** nennt die Rückfrage ausdrücklich, dass das Token nie abläuft, und die Liste zeigt „läuft nicht ab“

### Requirement: Agenten-Tokens widerrufen und ablaufen lassen

Der Betreiber MUSS jedes aktive Token widerrufen können; der Widerruf MUSS bestätigt und protokolliert werden. Ein widerrufenes oder abgelaufenes Token MUSS ab der nächsten Anfrage abgelehnt werden. Die Liste MUSS je Token Name, Stufe, Präfix, Ablauf, letzte Nutzung und Status (aktiv, abgelaufen, widerrufen) zeigen.

#### Scenario: Widerruf

- **WHEN** der Betreiber ein aktives Token widerruft
- **THEN** lehnt der Endpunkt die nächste Anfrage mit diesem Token ab, und die Liste zeigt es als widerrufen

#### Scenario: Ablauf

- **WHEN** ein Token mit 30 Tagen Gültigkeit 30 Tage alt ist
- **THEN** lehnt der Endpunkt es ab, ohne dass jemand eingreift

### Requirement: Nur der Betreiber verwaltet Tokens

Tokens DÜRFEN NUR über die Oberfläche mit gültiger Sitzung angelegt, geändert oder widerrufen werden. Ein Agenten-Token und der Zugangsschlüssel der App DÜRFEN die Seite der Agenten-Zugänge NICHT öffnen. Kein Werkzeug des Endpunkts DARF Tokens, Stufen oder Einstellungen von Lector ändern.

#### Scenario: Agent fragt nach mehr Rechten

- **WHEN** ein Agent die Werkzeugliste des Endpunkts abruft
- **THEN** enthält sie kein Werkzeug, das Tokens, Stufen oder Einstellungen betrifft

### Requirement: Token-Prüfung am Endpunkt

Jede Anfrage an `/mcp` MUSS ein Token im `Authorization`-Header tragen, mit oder ohne Präfix `Bearer`. Nur ein bekanntes, nicht widerrufenes, nicht abgelaufenes Agenten-Token DARF Zugriff geben. Sonst MUSS die Antwort 401 mit `WWW-Authenticate: Bearer` sein, ohne Daten und ohne Hinweis auf den Grund. Ein Sitzungs-Cookie und ein Zugangsschlüssel der App MÜSSEN dort wirkungslos sein. Ist die Prüfung nicht möglich, MUSS der Endpunkt ablehnen. Token-Werte DÜRFEN NICHT in Logs oder Meldungen erscheinen.

#### Scenario: Ohne Token

- **WHEN** jemand `/mcp` ohne `Authorization`-Header aufruft
- **THEN** antwortet Lector mit 401 und `WWW-Authenticate: Bearer`

#### Scenario: Falsches Token

- **WHEN** jemand `/mcp` mit einem unbekannten, widerrufenen oder abgelaufenen Token aufruft
- **THEN** antwortet Lector mit 401, und die Antwort unterscheidet die drei Fälle nicht

#### Scenario: Sitzung oder App-Schlüssel statt Agenten-Token

- **WHEN** ein angemeldeter Browser oder die App mit ihrem Zugangsschlüssel `/mcp` aufruft
- **THEN** antwortet Lector mit 401

#### Scenario: Agenten-Token an anderer Stelle

- **WHEN** jemand mit einem gültigen Agenten-Token `/api/v1/invoices` oder `/invoices` aufruft
- **THEN** gilt das Token dort nicht, und Lector antwortet wie ohne Anmeldung

### Requirement: Rate-Limit

Lector MUSS Anfragen an `/mcp` je Client-Adresse begrenzen. Über der Grenze MUSS die Antwort 429 sein, ohne dass ein Werkzeug ausgeführt wird. Die Grenze MUSS einstellbar sein.

#### Scenario: Zu viele Anfragen

- **WHEN** eine Adresse die Grenze überschreitet
- **THEN** antwortet Lector mit 429, bis das Zeitfenster abgelaufen ist

### Requirement: Letzte Nutzung

Bei jeder angenommenen Anfrage MUSS Lector die letzte Nutzung des Tokens festhalten, höchstens einmal je Minute und Token.

#### Scenario: Nutzung sichtbar

- **WHEN** ein Agent das Token um 10:00 und 10:00:30 nutzt
- **THEN** zeigt die Liste „zuletzt genutzt“ um 10:00, und es gab höchstens eine Schreiboperation dafür

### Requirement: Keine OAuth-Anmeldung

Der Endpunkt DARF KEINE OAuth-Anmeldung anbieten. Anfragen an `/.well-known/oauth-protected-resource` und `/.well-known/oauth-authorization-server` (auch mit angehängtem Pfad) MÜSSEN mit 404 beantwortet werden, ohne Anmeldung und ohne Weiterleitung, damit ein MCP-Client auf die Eingabe eines Tokens ausweicht.

#### Scenario: Erkennung durch Paperclip

- **WHEN** Paperclip beim Prüfen der Adresse `/.well-known/oauth-protected-resource/mcp` abruft
- **THEN** antwortet Lector mit 404, und Paperclip bietet die Eingabe eines Tokens an

### Requirement: Stufen begrenzen die Werkzeuge

Jedes Token MUSS genau eine Stufe tragen, die die erreichbaren Werkzeuge nach oben begrenzt: 0 lesen, 1 pflegen, 2 exportieren; jede Stufe schließt die niedrigeren ein. Die Werkzeugliste MUSS nur Werkzeuge bis zur Stufe des Tokens enthalten. Der Aufruf eines höheren Werkzeugs MUSS abgelehnt werden, mit einer Meldung, die die nötige Stufe nennt.

#### Scenario: Werkzeugliste nach Stufe

- **WHEN** ein Agent mit einem Token der Stufe 1 die Werkzeugliste abruft
- **THEN** enthält sie die Werkzeuge der Stufen 0 und 1, aber kein Export-Werkzeug

#### Scenario: Aufruf über der Stufe

- **WHEN** ein Agent mit Stufe 1 den Export aufruft
- **THEN** wird nichts ausgeführt, und die Meldung nennt Stufe 2 als Voraussetzung

### Requirement: Stufe 0 – Lesen

Mit Stufe 0 MUSS ein Agent lesen können: eine Übersicht mit Kennzahlen (offene Rechnungen, zu überweisende Rechnungen, Export-Stand, letzter Sync); Rechnungen mit Titel, Korrespondent, Datum, Betrag, Empfänger, Zahlart, Fälligkeit, überwiesen ja/nein, Export-Stand und Link, filterbar nach Suchtext, Zeitraum, Kontext IT-Consulting, Export-Stand und „zu überweisen“; das Detail einer Rechnung mit Zahldaten, Verlauf und Treffern im Belegabgleich; Verarbeitungsvorgänge mit Status und Fehler; die Archivsuche nach Metadaten. Lesende Werkzeuge DÜRFEN NICHTS ändern und den Inhalt oder Text von Dokumenten NICHT liefern.

#### Scenario: Offene Überweisungen

- **WHEN** ein Agent die Rechnungen mit dem Filter „zu überweisen“ und Kontext IT-Consulting abfragt
- **THEN** erhält er genau diese Rechnungen mit Betrag, Fälligkeit, Empfänger und Link, die früheste Fälligkeit zuerst

#### Scenario: Kein Dokumenttext

- **WHEN** ein Agent das Detail einer Rechnung abruft
- **THEN** enthält die Antwort Metadaten und Zahldaten, aber nicht den OCR-Text des Dokuments

### Requirement: Stufe 1 – Pflegen

Mit Stufe 1 MUSS ein Agent zusätzlich eine Rechnung als überwiesen markieren oder die Markierung aufheben, Zahlart und Fälligkeit korrigieren, den Empfänger setzen und eine Rechnung zum sevDesk-Export vormerken können. Es MÜSSEN dieselben Regeln wie für diese Aktionen in der Oberfläche gelten; Vormerken DARF NICHT exportieren.

#### Scenario: Als überwiesen markieren

- **WHEN** ein Agent mit Stufe 1 eine Rechnung als überwiesen markiert
- **THEN** zeigt Lector sie als überwiesen, Paperless trägt Feld und Tag wie bei der Markierung in der Oberfläche, und die Rechnung fällt aus „zu überweisen“

#### Scenario: Vormerken mit Rückfragegrund

- **WHEN** ein Agent eine Rechnung vormerkt, für die der Abgleich eine mögliche Dublette meldet
- **THEN** behandelt Lector sie wie beim Vormerken in der Oberfläche, und die Antwort nennt den Grund

### Requirement: Stufe 2 – Exportieren

Mit Stufe 2 MUSS ein Agent zusätzlich eine einzelne Rechnung nach sevDesk exportieren können. Es MÜSSEN dieselben Prüfungen vor dem Export gelten wie in der Oberfläche. Eine harte Sperre oder ein Rückfragegrund MUSS den Export verhindern; eine Bestätigung von Rückfragegründen durch einen Agenten DARF es NICHT geben. Ein Sammel-Export über ein Werkzeug DARF es NICHT geben.

#### Scenario: Export ohne Gründe

- **WHEN** ein Agent mit Stufe 2 eine Rechnung ohne Sperre und ohne Rückfragegrund exportiert
- **THEN** ist der Beleg in sevDesk angelegt, Lector führt sie als exportiert, und die Antwort nennt die Beleg-Referenz

#### Scenario: Export mit Rückfragegrund

- **WHEN** ein Agent eine Rechnung exportieren will, für die eine mögliche Dublette gemeldet ist
- **THEN** wird nicht exportiert, und die Meldung nennt den Grund und dass ein Mensch entscheiden muss

### Requirement: Nur bekannte Ziele

Werkzeuge, die auf eine Rechnung oder ein Dokument wirken, MÜSSEN nur Rechnungen und Dokumente betreffen, die Lector führt. Ein unbekanntes Ziel MUSS abgelehnt werden, ohne Paperless oder sevDesk anzufragen.

#### Scenario: Unbekannte Rechnung

- **WHEN** ein Agent eine Rechnungs-ID nennt, die Lector nicht kennt
- **THEN** wird nichts geändert, und die Meldung nennt das Ziel als unbekannt

### Requirement: Kennzeichnung der Werkzeuge

Jedes Werkzeug MUSS seine Wirkung in der Beschreibung nennen und als lesend, ändernd oder einschneidend gekennzeichnet sein: Stufe 0 lesend, Stufe 1 ändernd, Stufe 2 einschneidend. Die Beschreibungen MÜSSEN darauf hinweisen, dass Titel, Korrespondent und Verwendungszweck Fremdtext aus Rechnungen sind.

#### Scenario: Einstufung in Paperclip

- **WHEN** Paperclip die Werkzeuge des Endpunkts einliest
- **THEN** sind die Werkzeuge der Stufe 0 als lesend und der Export als einschneidend gekennzeichnet

### Requirement: Protokoll und Rückmeldung für Agenten

Jeder ausgeführte Aufruf eines ändernden oder einschneidenden Werkzeugs MUSS im Agenten-Protokoll stehen, mit `agent:<Name des Tokens>` als Auslöser, Werkzeug, Ziel, Ergebnis und Zeitpunkt; auch abgelehnte Aufrufe. Wo Lector für eine Aktion schon einen Verlauf führt, MUSS der Auslöser dort ebenso erscheinen. Die Seite der Agenten-Zugänge MUSS die letzten Einträge zeigen. Die Antwort an den Agenten MUSS das Ergebnis auf Deutsch nennen, mit Link zu Rechnung oder Dokument, oder den Fehler, ohne Token-Werte oder Rohantworten von Paperless oder sevDesk.

#### Scenario: Markierung durch einen Agenten

- **WHEN** der Agent mit dem Token „frieda-finanzen“ eine Rechnung als überwiesen markiert
- **THEN** steht im Agenten-Protokoll ein Eintrag mit Auslöser `agent:frieda-finanzen`, und der Verlauf der Rechnung nennt denselben Auslöser
