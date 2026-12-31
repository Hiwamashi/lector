# Proposal

## Why

Ein gescannter Vertrag (23 Seiten, 2,7 MB) ist im Juni und im Dezember 2026 an der Texterkennung gescheitert: Document AI nimmt höchstens 41.943.040 Bytes je Anfrage an, der erste Block war 54.898.704 Bytes groß. Ursache ist das deklarierte Seitenformat. Die Seiten sind reine Scans mit 1239 × 1752 Pixeln, das PDF gibt sie aber mit 1239 × 1752 pt an (etwa A2). Lector rendert fest mit 200 dpi und rechnet sie dadurch auf 3442 × 4867 Pixel hoch, ohne neue Details zu gewinnen.

Lectors eigene Ergebnis-PDFs sind genauso aufgebaut (1 Pixel = 1 pt) und wären bei einem erneuten Durchlauf ebenso betroffen. Auch ohne den Abbruch entstünde aus dem Vertrag ein Ergebnis-PDF von 158 MB.

## What Changes

- Reine Scanseiten in PDFs werden nicht mehr über die Auflösung ihres Bildes hinaus gerendert, mindestens aber so groß wie A4 bei 200 dpi. Seiten mit sichtbarem Text oder Vektorinhalt und Seiten bis A4 bleiben wie bisher.
- Ein Block, der trotzdem zu groß für eine Anfrage an die Engine ist, wird vor dem Senden auf mehrere Anfragen verteilt. Fortschritt, Zwischenspeicher und Ergebnis bleiben blockweise wie bisher.
- Eine einzelne Seite über der Grenze führt ohne Anfrage an die Engine zu einer verständlichen Fehlermeldung und sofort zu `failed`.
- Bewahrte Blockergebnisse aus der Zeit vor der Änderung gelten nicht mehr.

Nicht enthalten: verlustbehaftete Kompression (für die OCR-Eingabe oder das Ergebnis-PDF), eine Änderung der Seitengröße im Ergebnis-PDF und das Verkleinern großer Fotos oder TIFF-Seiten.

## Capabilities

### New Capabilities

Keine.

### Modified Capabilities

- `ocr-veredelung`: neue Anforderungen zur Renderauflösung von Scanseiten, zur Aufteilung zu großer Anfragen und zur einzelnen Seite über der Grenze.

## Impact

- **Code:** `app/pages.py` (Renderauflösung je Seite), `app/ocr/documentai.py` (Aufteilung), `app/pipeline.py` (`chunk_fingerprint`).
- **Tests:** `tests/test_pages.py`, `tests/test_ocr.py`, `tests/test_ocr_chunk_reuse.py`, `tests/test_pipeline.py`.
- **Doku:** `feature-documentation/` (`bildvorverarbeitung.md`, `ocr-adapter.md`, `chunk-teilergebnisse.md`), `prd/PROGRESS.md`.
- **Betrieb:** keine neuen Einstellungen, Abhängigkeiten oder Datenbankänderungen. Kosten je Seite bleiben gleich. Speicherbedarf und Größe der Ergebnis-PDFs sinken bei betroffenen Dokumenten.
