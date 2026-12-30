# Tasks

## 1. Renderauflösung von Scanseiten

- [x] 1.1 `_render_scale(page)` in `app/pages.py` nach D1 und Nutzung in `render_pdf`; Konstanten für die Mindestkante (2339 px) und `PDF_RENDER_REGEL`. Prüfen: neue Tests in `tests/test_pages.py` mit erzeugten PDFs für alle Szenarien der Anforderung: Scan 1239 × 1752 px auf 1239 × 1752 pt → lange Kante 2339 px; derselbe Scan mit unsichtbarem Textlayer (über `build_sandwich_pdf` erzeugt) → 2339 px; mit sichtbarem Text und mit Vektorlinie → 4867 px; A2 mit 200-dpi-Bild → 200 dpi; A4 mit 72-dpi-Bild → 200 dpi. Zusätzlich: mehrere Bilder (höchste Auflösung zählt), um 90° gedrehtes Bild, Bild in einem Formular → 200 dpi. Kantenlängen mit 1 px Toleranz.
- [x] 1.2 `chunk_fingerprint` in `app/pipeline.py` um `PDF_RENDER_REGEL` ergänzen (D4). Prüfen: neuer Test in `tests/test_pipeline.py`: Ein geänderter Wert der Konstante ergibt einen anderen Fingerabdruck; bestehende Fingerabdruck-Tests grün.
- [x] 1.3 Doku: Renderregel in `feature-documentation/bildvorverarbeitung.md`; neuer Bestandteil und einmalige Invalidierung in `feature-documentation/chunk-teilergebnisse.md`. Prüfen: Beide Dateien nennen Regel, Mindestkante und Ausnahmen so, wie der Code sie umsetzt.

## 2. Aufteilung zu großer Blöcke

- [x] 2.1 `DOCAI_MAX_REQUEST_BYTES` und `_split_by_size` in `app/ocr/documentai.py` nach D2, Zusammenführung in `process`. Prüfen: Tests in `tests/test_ocr.py` und `tests/test_ocr_chunk_reuse.py` mit herabgesetzter Grenze: Block über der Grenze → mehrere Anfragen, jede kodiert unter der Grenze, jede Seite genau einmal; `page_index` lückenlos und in Reihenfolge, auch im zweiten Block; Block unter der Grenze → genau eine Anfrage; ein Eintrag im Zwischenspeicher und eine Fortschrittsmeldung je Block; Wiederholversuch nutzt den aufgeteilten Block ohne Anfrage.
- [x] 2.2 Einzelne Seite über der Grenze → `OcrPermanentError` vor der ersten Anfrage des Blocks (D3). Prüfen: Adapter-Test (keine Anfrage, Meldung nennt Seitennummer im Dokument, Größe und Grenze, auch für eine Seite im zweiten Block) und Pipeline-Test (ein Versuch, `failed`, Original im Fehlerordner).
- [x] 2.3 Doku: Größengrenze, Aufteilung und Fehlerfall in `feature-documentation/ocr-adapter.md`. Prüfen: Grenzwert und Verhalten stimmen mit dem Code überein.

## 3. Gesamtprüfung und Rollout

- [x] 3.1 Gesamtlauf: `uv run pytest -q` und `uv run ruff check app tests` grün; Eintrag in `prd/PROGRESS.md`; `graphify update .` ausgeführt.
- [x] 3.2 Vertrag lokal ohne Google-Aufruf durch Rendern, Vorverarbeitung, `_split_by_size` und `build_sandwich_pdf` schicken. Prüfen: beide Blöcke ungeteilt und unter 20 MB, Ergebnis-PDF unter 60 MB, 23 Seiten. Die Datei bleibt außerhalb des Repositorys.
- [ ] 3.3 Nach Freigabe durch den Nutzer: Merge, Image-Build und Rollout über Komodo. Prüfen: `/healthz` 200.
- [ ] 3.4 Abnahme: Der Nutzer lädt den Vertrag neu hoch. Prüfen: Vorgang `done` mit 23 von 23 Seiten, Dokument in Paperless verknüpft, Volltextsuche findet ein Wort aus dem Vertrag, Seitenbild gut lesbar; Ergebnis in `prd/PROGRESS.md`.

## Workflow follow-up

- Nach der Abnahme den Change archivieren (`/opsx:archive`).
