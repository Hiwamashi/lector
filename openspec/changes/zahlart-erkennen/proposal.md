# Proposal

## Why

Lector liest aus Rechnungen IBAN und Betrag für den GiroCode, erkennt aber nicht, **wie** eine Rechnung bezahlt wird. Ob eine Rechnung noch überwiesen werden muss, sieht man deshalb weder in Lector noch in Paperless. Ein Finanz-Agent (Frieda Fuchs, Paperclip) soll Sascha melden, welche IT-Consulting-Rechnungen noch zu überweisen sind. Dafür braucht er die Zahlart und die Fälligkeit als lesbares Feld in Paperless.

## What Changes

- Lector erkennt für jede Rechnung die **Zahlart**: Überweisung, Lastschrift, Karte/PayPal, bereits bezahlt oder unbekannt. Die Erkennung ist deterministisch: bei E-Rechnungen aus dem Zahlungsmittel-Code, sonst aus Signalwörtern im Rechnungstext („wird per Lastschrift eingezogen“, „Betrag dankend erhalten“, „bitte überweisen bis …“).
- Lector erkennt das **Fälligkeitsdatum**: aus der E-Rechnung, aus einem Datum im Text („zahlbar bis 15.01.2027“) oder aus einer Frist („innerhalb von 14 Tagen“) ab dem Rechnungsdatum.
- Beides landet als Custom Field in Paperless: „Zahlart“ (Auswahlfeld) und „Fällig am“ (Datum). Die Felder legt Lector bei `PAPERLESS_AUTO_CREATE_FIELDS=true` selbst an.
- Neue Rechnungen werden beim Sync erkannt. Bestehende Rechnungen holt ein Nachlauf in kleinen Portionen nach.
- Die Rechnungsübersicht zeigt Zahlart und Fälligkeit und bekommt den Schnellfilter „Zu überweisen“ (Zahlart Überweisung oder unbekannt, nicht als überwiesen markiert). Die Dokumentansicht zeigt den erkannten Hinweis und lässt die Zahlart von Hand korrigieren. Eine Korrektur von Hand überschreibt die Erkennung nicht wieder.
- Eine Änderung des Feldes in Paperless (etwa durch einen Agenten) übernimmt Lector beim nächsten Sync.
- Die JSON-Schnittstelle (`/api/v1/invoices`) liefert Zahlart und Fälligkeit und kennt denselben Filter.

Nicht Teil dieses Changes:

- Eigener Zugang für Frieda zu Lector. Frieda liest die Felder über den bestehenden Agenten-Zugang zu Paperless (Spec `agenten-zugang`, Gruppe `agents`). Ein eigener Lector-Zugang würde über die KIT-Plattform (OIDC) laufen und ist ein eigener Change.
- KI-Bewertung der Zahlart. Die Erkennung bleibt regelbasiert.
- Abgleich mit Bankumsätzen. Den macht Frieda in sevDesk.
- Änderungen am sevDesk-Export. Die Steuerregel 10 (Kleinunternehmer, § 19 UStG) bleibt unverändert.
- iOS-App. Sie bekommt die Felder über die Schnittstelle, die Anzeige folgt bei Bedarf.

## Capabilities

### New Capabilities

- `zahlart-erkennung`: Erkennung von Zahlart und Fälligkeit einer Rechnung, Rückschreiben nach Paperless, Korrektur von Hand, Anzeige und Filter in Lector und Auslieferung über die Schnittstelle.

### Modified Capabilities

- `rechnungs-sync`: Zahlart und Fälligkeit gehören zu den aus Paperless übernommenen Angaben, deren Änderung ein Schreiben auslöst.

## Impact

- `app/girocode.py` oder ein neues Modul `app/zahlart.py` (Erkennung, rein und ohne Netzwerk), `app/paperless_sync.py` (Erkennung beim Sync, Nachlauf, Rückschreiben, Spiegeln), `app/repository.py` und `app/db.py` (neue Spalten per Migration), `app/config.py` (Feldnamen `CF_PAYMENT_METHOD`, `CF_DUE_DATE`), `app/main.py` und Templates (`invoices.html`, `partials/invoice_rows.html`, `partials/invoice_sections.html`), `app/api_invoices.py`.
- Paperless: zwei neue Custom Fields. Kein neuer externer Dienst.
- Doku: `feature-documentation/paperless-integration/zahlart.md` (neu), `girocode.md`, `rechnungs-ui.md`, `sync-und-aktionen.md`, `feature-documentation/konfiguration.md`, `.env.example`, `PRODUCT.md` und `CLAUDE.md` (Zahlart zählt zu den Lector-eigenen Zahldaten).
