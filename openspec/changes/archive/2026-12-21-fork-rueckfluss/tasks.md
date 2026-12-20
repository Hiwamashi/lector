# Tasks

## 1. Dateiname aus Content-Disposition

- [x] 1.1 `filename_from_disposition` in `app/paperless.py` (Vorlage JAC-Fork) und Nutzung in `download_original` (Ersatzname `<id>.bin`); Herkunft im Docstring. Prüfen: `tests/test_paperless_dateiname.py` (Paperless mit beiden Formen, Umlaut über `filename*`, nur `filename`, ohne Anführungszeichen, leer, ohne Parameter) grün.
- [x] 1.2 Aufrufer absichern: SevDesk-Upload nutzt den sauberen Namen und MIME-Typ, E-Rechnungs-Erkennung per `.xml` funktioniert mit beiden Header-Formen. Prüfen: Tests in den bestehenden Testdateien für `export_invoice` und `_extract_payment` mit einem Header `filename="a.xml"; filename*=utf-8''a.xml`; `feature-documentation/` (SevDesk-Export) um den Dateinamen ergänzt.

## 2. Dauerhafte Fehler der Texterkennung

- [x] 2.1 `OcrPermanentError` in `app/ocr/base.py` (exportiert wie die übrigen Typen); Document-AI-Adapter übersetzt `InvalidArgument` in `OcrPermanentError` mit verständlicher Meldung (D2). Prüfen: Adapter-Test mit gefälschtem Client: `InvalidArgument` → `OcrPermanentError`, `ServiceUnavailable`/`DeadlineExceeded`/`ResourceExhausted` → unverändert weitergereicht.
- [x] 2.2 `app/pipeline.py`: bei `OcrPermanentError` kein `retry_scheduled`, sondern sofort der Weg der erreichten Versuchsgrenze (Original nach `ERROR_DIR`, `failed`, Verlaufseintrag). Prüfen: Pipeline-Tests „Texterkennung lehnt den Inhalt dauerhaft ab“ (ein Versuch, `failed`, Original im Fehlerordner) und „Vorübergehender Fehler“ (weiter `retry_scheduled`); `feature-documentation/pipeline-lifecycle-retry.md` ergänzt.

## 3. Ortszeit

- [x] 3.1 `tzdata` als Laufzeitabhängigkeit (`pyproject.toml`, `uv.lock`); neues `app/zeit.py` mit `zone()` und `ortszeit()` (D3). Prüfen: `tests/test_zeit.py` – Umrechnung UTC→Europe/Berlin im Winter und Sommer, naive Werte als UTC, unbekannte Zone fällt auf Europe/Berlin zurück, funktioniert ohne System-Zonendaten (über `tzdata`).
- [x] 3.2 Alle Anzeigen auf `ortszeit()` umstellen: `_fmt_dt`, `_fmt_date`, `_fmt_iso_dt` in `app/main.py`, Meldungen in `app/pipeline.py` und `app/recovery.py`; kein `astimezone()` ohne Zone mehr in `app/`. Prüfen: `rg -n "astimezone\(\)" app` leer; bestehende Tests der Anzeige grün; Doku zur Zeitzone in `feature-documentation/konfiguration.md`.

## 4. Abschluss

- [x] 4.1 Gesamtprüfung: `uv run pytest -q` und `uv run ruff check app tests` grün; `prd/PROGRESS.md` um den Rückfluss aus dem JAC-Fork ergänzt; `graphify update .`.
- [x] 4.2 Rollout: Merge, Image-Build, Komodo. Prüfen: Uhrzeit eines neuen Verlaufseintrags entspricht der Ortszeit (Europe/Berlin); `/healthz` 200; Ergebnis in `prd/PROGRESS.md`. — *Erledigt 2026-12-21: Image aus Merge `f043115` über Komodo ausgerollt, `/healthz` 200. Die Uhrzeit eines bestehenden Vorgangs ist unverändert (18.12.2026 11:08), die Anzeige war also schon vorher in Ortszeit; `tzdata` sichert das jetzt unabhängig vom Image ab.*

## Workflow follow-up

- Nach dem Rollout Change archivieren (`/opsx:archive`).
