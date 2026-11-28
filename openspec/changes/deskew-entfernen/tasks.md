# Tasks

## 1. Schieflagenkorrektur aus der Aufbereitung entfernen

- [x] 1.1 `app/preprocessing.py`: `estimate_skew_angle` und `deskew` entfernen; `preprocess_page` setzt `visible = img` und leitet `ocr` nur über `PREPROCESS_CONTRAST` ab (D1, D2). Modul-Docstring umschreiben: keine Drehung mehr, weder Orientierung noch Schieflage, mit Begründung (Eingangswege liefern gerade Seiten, `minAreaRect` verdrehte E-Mail-Ausdrucke). Ungenutzte Importe entfernen (`cv2` bleibt für CLAHE). Prüfen: `uv run ruff check app/preprocessing.py` ohne Befund.
- [x] 1.2 `app/config.py`: Feld `preprocess_deskew` entfernen, Kommentar zur Vorverarbeitung anpassen (D3). Prüfen: neuer Test in `tests/test_preprocessing.py` (oder `tests/test_config.py`, falls vorhanden): `Settings(PREPROCESS_DESKEW="true")` lässt sich ohne Fehler anlegen und hat kein Attribut `preprocess_deskew`.
- [x] 1.3 `tests/test_preprocessing.py`: `test_estimate_skew_on_straight_page`, `test_deskew_corrects_rotation` und `test_deskew_applies_identically_to_both_images` entfernen; `PREPROCESS_DESKEW` aus den übrigen Tests streichen. Neue Tests: (a) eine absichtlich um 7° gedrehte Seite kommt bei beiden Schalterstellungen von `PREPROCESS_CONTRAST` mit unveränderter `visible`-Ebene (pixelgleich zum Eingang) heraus; (b) eine Seite im E-Mail-Layout (Kopfzeilen oben links, Block mittig, eingerückte Kurzzeilen) bleibt pixelgleich; (c) `visible.size == ocr.size` und `ocr` entspricht `enhance_contrast(visible)`. Prüfen: `uv run pytest tests/test_preprocessing.py` grün.
- [x] 1.4 `feature-documentation/bildvorverarbeitung.md`: Deskew-Abschnitt entfernen, Abschnitt „Orientierung: kein lokales Auto-Rotate" zu „Keine Drehung durch Lector" erweitern (Auto-Rotate und Deskew, je mit Grund; Beispiel #1613 und 20,7°-Fehlwinkel). Prüfen: `rg -i deskew feature-documentation/bildvorverarbeitung.md` trifft nur noch den Abschnitt zur Entfernung.

## 2. Pipeline und Chunk-Fingerabdruck

- [x] 2.1 `app/pipeline.py`: `str(bool(settings.preprocess_deskew))` aus `chunk_fingerprint` streichen (D4); Docstring („Rasterung und Schieflagenkorrektur bitgenau reproduzierbar") auf „Rasterung" kürzen; Kommentar in `_handle_ocr` prüfen. Prüfen: `uv run pytest tests/test_pipeline.py` grün, nachdem in 2.2 die Parametrisierung angepasst ist.
- [x] 2.2 `tests/test_pipeline.py` und `tests/test_ocr_chunk_integration.py`: `PREPROCESS_DESKEW` aus den Settings-Fixtures streichen; den Fall `{"PREPROCESS_DESKEW": "true"}` aus `test_fingerprint_changes_with_every_relevant_condition` entfernen. Prüfen: beide Testdateien grün.
- [x] 2.3 `app/pdfbuilder.py` Docstring („schieflagenkorrigiert" streichen) und `feature-documentation/sandwich-pdf.md` („nur schieflagenkorrigiert" → „unverändert, in Farbe"); `feature-documentation/chunk-teilergebnisse.md`: `PREPROCESS_DESKEW` aus der Tabelle der Fingerabdruck-Bestandteile und den Satz zur bitgenauen Reproduzierbarkeit anpassen, Hinweis auf die einmalige Invalidierung beim Update ergänzen. Prüfen: `rg -i "schieflage|deskew" app/pdfbuilder.py feature-documentation/sandwich-pdf.md feature-documentation/chunk-teilergebnisse.md` ohne Treffer außer dem Invalidierungshinweis.

## 3. Konfiguration, Beispiele und Projektdoku

- [x] 3.1 `.env.example` und `docker-compose.example.yml`: `PREPROCESS_DESKEW` entfernen. `feature-documentation/konfiguration.md`: Zeile auf `PREPROCESS_CONTRAST` reduzieren, Hinweis „`PREPROCESS_DESKEW` entfällt, wird ignoriert". README-Abschnitt zur Orientierung ergänzen (auch keine Schieflagenkorrektur mehr, nur noch `PREPROCESS_CONTRAST`). Prüfen: `rg PREPROCESS_DESKEW .env.example docker-compose.example.yml README.md feature-documentation/konfiguration.md` trifft nur Hinweise auf die Entfernung.
- [x] 3.2 `feature-documentation/ios-app/erfassung-und-pdf.md` (Abschnitt „Begradigung durch VisionKit und Deskew": nur noch VisionKit begradigt) und `feature-documentation/ios-app/abnahme.md` (Abnahmepunkt zur doppelten Begradigung anpassen). Prüfen: `rg -i deskew feature-documentation/ios-app` ohne Treffer.
- [x] 3.3 `prd/PROGRESS.md`: Abschnitt für den Change (Ursache #1613, bewusste Abweichung vom PRD §3.1, Hinweis auf einmalige Cache-Invalidierung), Zeile „Bildvorverarbeitung (Deskew/Kontrast…)" in der Feature-Tabelle anpassen. `CLAUDE.md`: Tech-Stack-Zeile Bildvorverarbeitung, Architektur-Eckpunkt Sandwich-PDF, ENV-Liste und den Hinweis „Ein `PREPROCESS_AUTOROTATE` gibt es nicht" um Deskew ergänzen. Das PRD selbst bleibt unverändert. Prüfen: `rg -n -i deskew CLAUDE.md prd/PROGRESS.md` zeigt nur Hinweise auf die Entfernung bzw. historische Abschnitte.

## 4. Gesamtprüfung

- [x] 4.1 `uv run pytest`, `uv run ruff check .`, `graphify update .`, `openspec validate deskew-entfernen` (ohne `--strict`, wie bei früheren Changes wegen deutscher Normwörter). Abschließend `rg -n -i "deskew|preprocess_deskew|estimate_skew" app tests` ohne Treffer. Prüfen: alle Befehle ohne Fehler.

## Workflow follow-up

- Image auf dem NAS ausrollen; optional `PREPROCESS_DESKEW` aus der NAS-Compose-Datei entfernen.
- Abnahme: das Original von #1613 aus `processed` erneut einwerfen und in Paperless prüfen, dass Seite 1 gerade ist und die Textmarkierung sitzt. Danach das schiefe #1613 durch das neue Dokument ersetzen.
- Change archivieren, wenn die Abnahme erfolgt ist.
