# Proposal

## Why

Die lokale Schieflagenkorrektur (Deskew) hat ein gerades Dokument schief gedreht: Paperless
#1613, ein PDF-Ausdruck einer E-Mail, ist auf Seite 1 sichtbar verdreht. Der Schätzer legt
`cv2.minAreaRect` um alle Textpixel. Bei Seiten, deren Text keinen rechteckigen Block bildet
(E-Mail-Kopf oben links, Logo mittig, eingerückte Kurzzeilen), ist eine gedrehte Box kleiner
als die gerade. Der Schätzer meldet dann einen Winkel, den es nicht gibt. Eine nachgebaute Seite
in diesem Layout ergibt 20,7°, eine Fließtextseite 0°.

Gleichzeitig bringt der Schritt in diesem Betrieb keinen Nutzen. Alle Eingangswege liefern
schon gerade Seiten: Der Profi-Scanner begradigt selbst, die iOS-App nutzt
`VNDocumentCameraViewController` mit Rand- und Perspektivkorrektur, digital erzeugte PDFs sind
per Definition gerade. Deskew kann hier nur schaden. Das ist dieselbe Lage wie beim früheren
Auto-Rotate, das aus demselben Grund entfernt wurde.

## What Changes

- **BREAKING** Die Schieflagenkorrektur entfällt ersatzlos. Lector dreht Seiten weder um
  kleine Winkel noch um 90°/180°/270°.
- **BREAKING** Die Umgebungsvariable `PREPROCESS_DESKEW` entfällt. Ein gesetzter Wert wird wie
  jede unbekannte Variable stillschweigend ignoriert. Der Dienst startet weiter.
- Die sichtbare Ebene im Sandwich-PDF ist das gerenderte Seitenbild ohne jede Bildaufbereitung,
  in Farbe.
- Die OCR-Eingabe ist dasselbe Bild, bei `PREPROCESS_CONTRAST` in Graustufen mit CLAHE.
  Unverändert bleibt: beide Bilder haben dieselbe Geometrie, der Textlayer liegt deckungsgleich.
- Der Chunk-Fingerabdruck enthält den Deskew-Schalter nicht mehr. Bewahrte Blockergebnisse aus
  der Zeit vor dem Update werden dadurch einmalig nicht wiederverwendet (siehe design.md).
- Nicht Teil des Changes: bereits an Paperless übergebene, schief gedrehte Dokumente wie #1613.
  Sie lassen sich durch erneutes Einwerfen des Originals neu erzeugen.

## Capabilities

### New Capabilities

### Modified Capabilities
- `ocr-veredelung`: Die Anforderung „Jede Seite wird vor der Texterkennung aufbereitet" entfällt
  samt Schieflagenkorrektur und `PREPROCESS_DESKEW`. Ihr verbleibender Teil, die Kontrastanpassung
  nur für die OCR-Eingabe, wird als neue Anforderung gefasst. Die Anforderung „Seitenorientierung wird nicht lokal
  korrigiert" wird dazu erweitert, dass Lector Seiten überhaupt nicht dreht. Die Anforderung zum
  durchsuchbaren PDF verbietet jede Bildaufbereitung an der sichtbaren Ebene.

## Impact

- `app/preprocessing.py`: `estimate_skew_angle` und `deskew` entfallen; `preprocess_page` leitet
  nur noch die OCR-Eingabe ab.
- `app/config.py`: Feld `preprocess_deskew` entfällt.
- `app/pipeline.py`: `chunk_fingerprint` ohne Deskew-Schalter; Docstring anpassen.
- `app/pdfbuilder.py`: nur Docstring.
- Tests: `tests/test_preprocessing.py` (Deskew-Tests entfernen, „keine Drehung" absichern),
  `tests/test_pipeline.py` (Fingerprint-Parametrisierung), `tests/test_ocr_chunk_integration.py`.
- Konfiguration und Beispiele: `.env.example`, `docker-compose.example.yml`, README.
- Doku: `feature-documentation/bildvorverarbeitung.md`, `sandwich-pdf.md`, `konfiguration.md`,
  `chunk-teilergebnisse.md`, `ios-app/erfassung-und-pdf.md`, `ios-app/abnahme.md`,
  `prd/PROGRESS.md` (bewusste Abweichung vom PRD §3.1), `CLAUDE.md`.
- Abhängigkeiten: OpenCV bleibt für CLAHE nötig. Keine Datenbankmigration, keine Änderung an
  UI, API oder iOS-App.
- Betrieb: `PREPROCESS_DESKEW` kann aus der NAS-Compose-Datei entfernt werden, muss aber nicht.
