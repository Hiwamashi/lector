# Design

## Context

Siehe proposal.md (Why). Stand im Code:

- `app/paperless.py` `download_original`: `disposition.split("filename=", 1)[1].strip('"; ')`.
  Bei `filename="a.pdf"; filename*=utf-8''a.pdf` entsteht `a.pdf"; filename*=utf-8''a.pdf`
  (gekürzt um Randzeichen). Aufrufer: `PaperlessSync._extract_payment` (prüft per Endung, ob eine
  E-Rechnungs-XML vorliegt; trifft heute nur zufällig, weil der Rest ebenfalls auf `.xml` endet)
  und `PaperlessSync.export_invoice` (Name und MIME-Typ des SevDesk-Uploads).
- `app/pipeline.py`: jede Ausnahme in der Verarbeitung führt bis `RETRY_MAX` zu
  `retry_scheduled`. `app/ocr/documentai.py` ruft `process_document` ohne eigene
  Fehlerunterscheidung.
- Zeit: `_fmt_dt`/`_fmt_date` in `app/main.py`, `app/pipeline.py:227` und
  `app/recovery.py:212` nutzen `astimezone()` ohne Zone, also die Systemzone des Prozesses.
  Das Image (`python:3.15-slim`) bringt vermutlich keine Zonendaten mit, `uv.lock` enthält kein
  `tzdata`. `TZ` ist in `Settings.tz` (Standard `Europe/Berlin`) und in der Compose-Datei gesetzt.
- Vorlage im JAC-Fork: `filename_from_disposition` (`app/paperless.py`) mit Test
  `tests/test_paperless_dateiname.py`, `OcrPermanentError` (`app/ocr/base.py`), `app/zeit.py`
  mit Test `tests/test_zeit.py`.

## Goals / Non-Goals

**Goals:**
- Die drei Fehler beheben, mit Tests, ohne Verhalten außerhalb davon zu ändern.

**Non-Goals:**
- Keine weiteren Fork-Teile (Verträge, Rechnungsablage, PostgreSQL, Textract, Design).
- Keine Upload-Obergrenze (bei uns bewusst unbegrenzt).
- Kein Umbau der Wiederholungslogik über die Ausnahme für dauerhafte Fehler hinaus.

## Decisions

**D1 Dateiname nach RFC 6266/5987, Funktion aus dem Fork.**
`filename_from_disposition(disposition, fallback)` parst die Parameter, bevorzugt `filename*`
(mit Zeichensatz, URL-dekodiert) und fällt auf `filename` und dann auf `<id>.bin` zurück.
Übernahme mit Test aus dem Fork; Herkunft im Docstring vermerkt. *Alternative:*
`email.message`-Parser der Standardbibliothek; verworfen, weil er `filename*` mit Leerzeichen
und fehlerhaften Zeichensätzen weniger vorhersagbar behandelt als die kleine, getestete Funktion.

**D2 Dauerhafter Fehler als eigene Ausnahme.**
`OcrPermanentError(RuntimeError)` in `app/ocr/base.py`. Der Document-AI-Adapter übersetzt
`google.api_core.exceptions.InvalidArgument` (HTTP 400, z. B. ungültiges oder nicht
verarbeitbares Dokument) in `OcrPermanentError` mit einer Meldung, die sagt, dass ein Wiederholen
nicht hilft. Alles andere (Zeitüberschreitung, `ResourceExhausted`, `ServiceUnavailable`,
`InternalServerError`, Netzfehler, auch `PermissionDenied` als Konfigurationsfehler, der nach einer
Korrektur gelingen soll) bleibt wiederholbar. Die Pipeline prüft vor dem Einplanen
`isinstance(error, OcrPermanentError)` und geht dann direkt den Weg „Versuchsgrenze erreicht“.
*Alternative:* Statuscode-Liste in der Pipeline; verworfen, weil die Pipeline engine-unabhängig
bleiben soll (Adapter-Interface).

**D3 Ortszeit über ein zentrales Modul und `tzdata`.**
Neues Modul `app/zeit.py` mit `zone()` (aus `Settings.tz`/`TZ`, Rückfall `Europe/Berlin`) und
`ortszeit(value)` (naive Werte gelten als UTC). Alle Anzeigen (`_fmt_dt`, `_fmt_date`, Meldungen
in `pipeline.py` und `recovery.py`) laufen darüber. `tzdata` wird Laufzeitabhängigkeit, damit
`zoneinfo` unabhängig vom Basis-Image Zonendaten findet. *Alternative:* `tzdata` per `apt` im
Dockerfile; verworfen, weil das Python-Paket auch lokal und in Tests greift und das Image schlank
bleibt.

## Risks / Trade-offs

- [Ein vorübergehender Fehler wird als dauerhaft eingestuft und nicht wiederholt] → Nur
  `InvalidArgument` gilt als dauerhaft; Tests decken die übrigen Klassen als wiederholbar ab. Ein
  falsch eingestufter Vorgang lässt sich wie jeder andere durch erneutes Einwerfen der Datei neu
  verarbeiten.
- [Document AI meldet einen Konfigurationsfehler (z. B. falsch formatierte Prozessor-ID) als
  `InvalidArgument`; dann landen eingehende Dateien sofort im Fehlerordner statt nach drei Versuchen]
  → Die Startprüfung erkennt fehlende Angaben; ein Formatfehler fällt beim ersten Dokument auf.
  Betroffene Dateien lassen sich aus dem Fehlerordner erneut einwerfen.
- [Uhrzeiten springen nach dem Rollout um eine bzw. zwei Stunden] → gewollt, falls sie bisher in UTC
  standen. Im Rollout einmal prüfen und in PROGRESS notieren.
- [Geänderter Dateiname ändert das Verhalten der E-Rechnungs-Erkennung im Rechnungs-Sync] → Die
  Erkennung per Endung `.xml` wird damit robuster, nicht schwächer; Test für beide Formen.

## Migration Plan

Normaler Merge nach `main`, Image-Build, Rollout über Komodo. Prüfen: eine Uhrzeit im Verlauf gegen
die Ortszeit, nächster SevDesk-Export mit sauberem Dateinamen. Rücknahme über das vorige Image.
