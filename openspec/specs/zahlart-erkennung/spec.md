# zahlart-erkennung Specification

## Purpose
Lector erkennt, wie und bis wann eine Rechnung zu bezahlen ist, damit Mensch und Agent ohne Blick ins Dokument sehen, welche Rechnungen noch überwiesen werden müssen.

## Requirements

### Requirement: Lector erkennt die Zahlart einer Rechnung

Für jede Rechnung MUSS Lector genau eine Zahlart bestimmen: `ueberweisung`, `lastschrift`, `karte_paypal`, `bezahlt` oder `unbekannt`. Bei einer E-Rechnung MUSS die Zahlart aus dem angegebenen Zahlungsmittel stammen. Sonst MUSS sie aus Signalwörtern im Rechnungstext stammen. Widersprechen sich Signale, MUSS gelten: bereits bezahlt vor Lastschrift vor Karte/PayPal vor Überweisung. Eine Rechnung ohne erkennbares Signal MUSS `unbekannt` erhalten. Lector MUSS festhalten, woher die Zahlart stammt (E-Rechnung, Text, von Hand) und welcher Textausschnitt sie begründet.

#### Scenario: Lastschrift im Text

- **WHEN** der Rechnungstext „Der Betrag wird per SEPA-Lastschrift von Ihrem Konto eingezogen“ enthält
- **THEN** ist die Zahlart `lastschrift` und der Hinweis nennt diesen Satz

#### Scenario: Bereits bezahlt schlägt Überweisung

- **WHEN** der Text eine IBAN des Rechnungsstellers und „Betrag dankend erhalten“ enthält
- **THEN** ist die Zahlart `bezahlt`

#### Scenario: E-Rechnung mit Zahlungsmittel

- **WHEN** eine XRechnung das Zahlungsmittel SEPA-Lastschrift angibt
- **THEN** ist die Zahlart `lastschrift`, Herkunft E-Rechnung, unabhängig vom Text

#### Scenario: Kein Signal

- **WHEN** der Text weder Zahlungshinweis noch IBAN enthält
- **THEN** ist die Zahlart `unbekannt`

### Requirement: Lector erkennt das Fälligkeitsdatum

Lector MUSS ein Fälligkeitsdatum bestimmen, wenn die Rechnung eines nennt: aus der E-Rechnung, aus einem Datum nach Signalwörtern wie „zahlbar bis“ oder „fällig am“, oder aus einer Frist in Tagen ab dem Rechnungsdatum. Ohne solchen Hinweis MUSS das Fälligkeitsdatum leer bleiben. Lector DARF KEIN Fälligkeitsdatum erfinden.

#### Scenario: Frist in Tagen

- **WHEN** eine Rechnung vom 02.01.2027 „zahlbar innerhalb von 14 Tagen“ enthält
- **THEN** ist das Fälligkeitsdatum der 16.01.2027

#### Scenario: Kein Hinweis

- **WHEN** die Rechnung keine Frist und kein Zahlungsziel nennt
- **THEN** bleibt das Fälligkeitsdatum leer

### Requirement: Zahlart und Fälligkeit stehen in Paperless

Lector MUSS Zahlart und Fälligkeitsdatum in die Paperless-Felder „Zahlart“ (Auswahl) und „Fällig am“ (Datum) schreiben; die Feldnamen MÜSSEN einstellbar sein. Fehlt ein Feld und ist das automatische Anlegen aus, MUSS Lector die Erkennung lokal speichern, nichts schreiben und eine Warnung protokollieren. Ein in Paperless bereits gesetzter Wert MUSS Vorrang vor der Erkennung haben und DARF von ihr NICHT überschrieben werden. Ausgenommen ist nur ein Wert, den Lectors eigene Erkennung geschrieben hat und der seitdem unverändert ist (Anforderung „Neubewertung nach geänderten Regeln“).

#### Scenario: Neue Rechnung

- **WHEN** eine neue Rechnung mit „bitte überweisen Sie bis 31.01.2027“ synchronisiert wird
- **THEN** steht in Paperless „Zahlart: Überweisung“ und „Fällig am: 31.01.2027“

#### Scenario: Wert in Paperless gesetzt

- **WHEN** ein Agent in Paperless die Zahlart einer Rechnung auf „Lastschrift“ setzt
- **THEN** zeigt Lector nach dem nächsten Sync „Lastschrift“ und die Erkennung ändert den Wert nicht zurück

### Requirement: Bestehende Rechnungen werden nachträglich erkannt

Für Rechnungen ohne Zahlart MUSS Lector die Erkennung in den regelmäßigen Sync-Läufen nachholen, je Lauf für eine begrenzte Zahl von Rechnungen, bis keine mehr offen ist. Der Nachlauf DARF die Anforderungen an die Bedienbarkeit während eines Sync-Laufs NICHT verletzen.

#### Scenario: Nachlauf

- **WHEN** 800 Rechnungen noch keine Zahlart haben
- **THEN** haben sie nach einigen Sync-Läufen alle eine Zahlart, und Lector bleibt währenddessen bedienbar

### Requirement: Neubewertung nach geänderten Regeln

Ändern sich die Erkennungsregeln (Regelstand erhöht), MUSS Lector Rechnungen, deren Zahlart aus seiner eigenen Erkennung stammt, in den Sync-Läufen einmal neu bewerten, in derselben Portion wie der Nachlauf. Weicht das neue Ergebnis ab, MUSS Lector Zahlart und Fälligkeit in Paperless und lokal ersetzen, aber nur, wenn der Wert in Paperless noch dem von Lector geschriebenen entspricht. Werte von Hand oder aus Paperless DARF die Neubewertung NICHT anfassen. Jede Rechnung MUSS je Regelstand höchstens einmal neu bewertet werden.

#### Scenario: Verbesserte Regel

- **WHEN** eine Rechnung mit „Ihr Konto wird automatisch belastet“ unter dem alten Regelstand als „Unbekannt“ erkannt wurde und die Regeln diesen Satz jetzt als Karte werten
- **THEN** steht nach einem der nächsten Sync-Läufe in Paperless und in Lector „Karte/PayPal“, und die Rechnung erscheint nicht mehr unter „Zu überweisen“

#### Scenario: Inzwischen von Hand geändert

- **WHEN** jemand den von Lector geschriebenen Wert in Paperless auf „Lastschrift“ geändert hat
- **THEN** bleibt „Lastschrift“ stehen, und die Neubewertung versucht es bei dieser Rechnung nicht erneut

### Requirement: Zahlart in der Oberfläche, korrigierbar von Hand

Die Rechnungsübersicht MUSS Zahlart und Fälligkeit je Rechnung zeigen und einen Filter „Zu überweisen“ anbieten: Zahlart Überweisung oder unbekannt, nicht als überwiesen markiert, sortiert nach Fälligkeit. Die Dokumentansicht einer Rechnung MUSS Zahlart, Fälligkeit, Herkunft und Hinweis zeigen und die Zahlart und das Fälligkeitsdatum von Hand ändern lassen. Eine Änderung von Hand MUSS nach Paperless geschrieben werden und DARF von einer späteren Erkennung NICHT überschrieben werden.

#### Scenario: Filter

- **WHEN** der Nutzer „Zu überweisen“ wählt
- **THEN** sieht er nur Rechnungen mit Zahlart Überweisung oder unbekannt, die nicht als überwiesen markiert sind, die früheste Fälligkeit zuerst

#### Scenario: Korrektur

- **WHEN** der Nutzer eine als Überweisung erkannte Rechnung auf Lastschrift ändert
- **THEN** steht in Paperless „Lastschrift“, die Herkunft ist „von Hand“, und die Rechnung erscheint nicht mehr unter „Zu überweisen“

### Requirement: Die Schnittstelle liefert Zahlart und Fälligkeit

Die JSON-Schnittstelle für Rechnungen MUSS je Rechnung Zahlart, Fälligkeitsdatum und Herkunft liefern und denselben Filter „zu überweisen“ wie die Oberfläche anbieten. Bestehende Felder und Filter MÜSSEN unverändert bleiben.

#### Scenario: Abfrage offener Überweisungen

- **WHEN** ein Client die Rechnungsliste mit dem Filter „zu überweisen“ abfragt
- **THEN** enthält die Antwort nur passende Rechnungen, jede mit Zahlart und Fälligkeitsdatum
