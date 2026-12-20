# Proposal

## Why

Ein Teil der Arbeit im JAC-Fork von Lector (Import unseres Commits `72bf38a`, seither eigenständig
weiterentwickelt) behebt Fehler, die auch bei uns bestehen. Drei davon sind klein, unabhängig von
den Fork-Umbauten (Verträge, PostgreSQL, AWS) und lohnen sich sofort:

- Der Dateiname eines Paperless-Originals wird falsch gelesen. Paperless schickt im Header
  `Content-Disposition` sowohl `filename` als auch `filename*`; unser Code hängt den zweiten
  Parameter an den Namen an. Betroffen ist mindestens der Beleg-Upload beim SevDesk-Export.
- Ein Dokument, das die Texterkennung inhaltlich ablehnt, wird trotzdem bis zu `RETRY_MAX`-mal im
  Abstand von 15 Minuten wiederholt. Das kostet Zeit und Aufrufe, ohne Aussicht auf Erfolg.
- Zeitangaben hängen an den Zonendaten des Containers. Das Image bringt keine mit, `TZ` greift
  dann womöglich nicht, und Uhrzeiten erscheinen in UTC.

## What Changes

- Dateiname aus `Content-Disposition` korrekt lesen: `filename*` (RFC 5987) vor `filename`,
  Rückfall auf einen Ersatznamen.
- Dauerhafte Fehler der Texterkennung erkennen: Lehnt die Engine den Inhalt ab, endet der Vorgang
  sofort auf `failed`, ohne weitere Versuche.
- Ortszeit unabhängig vom Basis-Image: Zonendaten als Python-Abhängigkeit, alle Anzeigen über eine
  zentrale Umrechnung in die Zone aus `TZ`.

## Capabilities

### New Capabilities

Keine.

### Modified Capabilities

- `sevdesk-export`: Der hochgeladene Beleg trägt den Dateinamen des Paperless-Originals.
- `verarbeitungs-lebenszyklus`: Dauerhafte Fehler der Texterkennung werden nicht wiederholt.

Die Ortszeit verlangt `verarbeitungs-historie` bereits („Zeitangaben erscheinen einheitlich in der
konfigurierten Zeitzone“); hier wird nur die Umsetzung abgesichert, die Spec bleibt unverändert.

## Impact

- Code: `app/paperless.py` (Dateiname), `app/ocr/base.py` und `app/ocr/documentai.py`
  (dauerhafter Fehler), `app/pipeline.py` (Wiederholung), neues Zeitmodul, `app/main.py` und
  `app/recovery.py` (Anzeige), `pyproject.toml`/`uv.lock` (`tzdata`).
- Tests: neue Tests für Dateiname, dauerhaften Fehler und Ortszeit.
- Herkunft: Ideen und Teile des Codes aus dem JAC-Fork (GPL-3.0-or-later wie Lector selbst).
