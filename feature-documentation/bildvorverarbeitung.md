# Seitenextraktion & Bildvorverarbeitung

**Module:** `app/pages.py` (Extraktion), `app/preprocessing.py` (Vorverarbeitung)

## Seitenextraktion (`extract_pages`)

Wandelt die Eingangsdatei in eine Liste von PIL-Bildern (eine pro Seite):

- **PDF:** `pypdfium2`-Rendering bei `PDF_RENDER_DPI` (200 DPI); reine Scanseiten mit zu groß
  angegebenem Format werden kleiner gerendert (siehe unten).
- **TIFF:** mehrseitig via `PIL.ImageSequence`.
- **Bild:** einseitig.

### Renderauflösung je PDF-Seite (`_render_scale`)

Manche Scans geben ihr Seitenformat viel zu groß an (z. B. 1239 × 1752 Pixel als 1239 × 1752 pt,
etwa A2; auch Lectors eigene Ergebnisse sind mit 1 px = 1 pt so aufgebaut). Mit festen 200 DPI
würden sie hochgerechnet, ohne Details zu gewinnen, und die Anfrage an die OCR-Engine würde zu
groß.

Eine **reine Scanseite** (auf der obersten Objektebene nur Bilder, höchstens unsichtbarer Text mit
Render-Modus 3) wird deshalb nicht über die höchste Auflösung ihrer Bilder hinaus gerendert:

```
Bildauflösung = sqrt(Pixelfläche / Bildfläche in pt²)    # Pixel je Punkt
Skalierung    = min(200 / 72, max(höchste Bildauflösung, 2339 / lange Seitenkante in pt))
```

- Die lange Kante erreicht mindestens **2339 Pixel** (`PDF_MIN_LONG_EDGE_PX`, A4 bei 200 DPI),
  soweit 200 DPI das hergeben. Seiten bis A4 werden daher immer mit 200 DPI gerendert, ebenso
  echte Großformate mit mindestens 200 DPI im Bild.
- Die Bildfläche ist die Determinante der Bildmatrix. Sie stimmt auch für gedrehte und schräg
  platzierte Bilder.

**Ausnahmen (immer 200 DPI):** sichtbarer Text, Pfad (Vektorgrafik), Schattierung, Formular-Objekt
(eigene Transformationen) oder ein unbekanntes Objekt auf der Seite; eine Anmerkung (z. B. Stempel, Freitext, Link); kein Bild; ein Bild ohne
verwertbare Fläche oder Pixelmaße. Damit laufen auch Scans mit weißem Hintergrundrechteck oder
Formular-Hülle wie bisher.

TIFF- und Bild-Eingänge werden nicht verkleinert. Die Regel trägt eine Versionsnummer
(`PDF_RENDER_REGEL`), die in den Chunk-Fingerabdruck eingeht und bei jeder Regeländerung erhöht
wird (siehe [chunk-teilergebnisse.md](chunk-teilergebnisse.md)).

## Vorverarbeitung pro Seite (`preprocess_page`)

`preprocess_page` liefert pro Seite ein Bildpaar `PreparedPage(visible, ocr)` (`app/preprocessing.py`).
Lector verändert dabei die Geometrie der Seite nicht: keine Drehung, keine Begradigung.

- **`visible`** (sichtbare Ebene): das gerenderte Seitenbild **unverändert in Farbe**. Es geht als
  sichtbare Ebene in das Sandwich-PDF (`build_sandwich_pdf`).
- **`ocr`** (Eingabe für die Texterkennung): bei `PREPROCESS_CONTRAST` Graustufen + CLAHE
  (lokaler Kontrastausgleich) auf demselben Bild. Ohne den Schalter ist `ocr` dasselbe Farbbild wie
  `visible`. Es geht nur an die OCR-Engine.

**Warum zwei Bilder:** Kontrastanhebung hilft der Texterkennung, kostet im Archivbild aber die
Farben (Stempel, Logos, Unterschriften, Textmarker). Das Archivbild soll die Farben des
Originals behalten; der Kontrast ist für die Maschine gedacht.

**Geometrie:** Beide Bilder stammen aus demselben Eingangsbild und haben dieselben Abmessungen.
CLAHE ändert nur Pixelwerte, nicht die Geometrie. Der unsichtbare Textlayer aus den
OCR-Koordinaten liegt daher deckungsgleich über der sichtbaren Ebene.

**Auswirkung auf die Flags:** `PREPROCESS_CONTRAST` wirkt nur auf die OCR-Eingabe. Der
Chunk-Fingerabdruck (`chunk_fingerprint`) enthält `PREPROCESS_CONTRAST` weiterhin. Ein
Schalter für die Schieflagenkorrektur gibt es nicht mehr (siehe unten).

**Speicher:** Bei aktiver Kontrastanpassung liegen pro Seite zwei Bilder im Speicher (Farbe und
Graustufen). Die Rohseiten werden nach der Aufbereitung in `_handle_ocr` freigegeben.

## Keine Drehung durch Lector (bewusste Entscheidung)

Lector dreht Seiten nicht. Weder um 90°, 180° oder 270° (Orientierung) noch um einen kleinen Winkel
(Schieflage). Die Leserichtung bestimmt die OCR-Engine (Document AI). Beide Eingriffe wurden
entfernt, aus unterschiedlichen Gründen.

### Schieflagenkorrektur (Deskew, entfernt)

Früher schätzte `estimate_skew_angle` den Schieflagewinkel über `cv2.minAreaRect` um alle
Textpixel (Otsu-Schwelle) und drehte die Seite um diesen Winkel. Der Schätzer scheiterte bei Seiten,
deren Text keinen rechteckigen Block bildet: Kopfzeilen oben links, ein mittiges Logo und
eingerückte Kurzzeilen (typisch für E-Mail-Ausdrucke). Eine gedrehte Umrandung ist dort kleiner
als die gerade, und der Schätzer meldete einen Winkel, den die Seite nicht hatte. Paperless #1613
(E-Mail-Ausdruck, Seite 1 sichtbar verdreht) ist so entstanden. Eine nachgebaute Seite in diesem
Layout ergab 20,7°, eine reine Fließtextseite 0°.

Der Schritt brachte im Betrieb keinen Nutzen, weil alle Eingangswege bereits gerade Seiten liefern:

- Profi-Scanner begradigen selbst.
- Die iOS-App nutzt `VNDocumentCameraViewController` mit Rand- und Perspektivkorrektur.
- Digital erzeugte PDFs sind gerade.

Folge: Eine Seite, die schief eingeht (z. B. Handyfoto ohne die App), bleibt schief. Document AI
erkennt leicht schiefen Text zuverlässig, und der Textlayer folgt den Token-Boxen auf dem
unveränderten Bild. Nur die Optik des Archivbildes leidet.

`PREPROCESS_DESKEW` entfällt. Ein gesetzter Wert wird stillschweigend ignoriert (`Settings` nutzt
`extra="ignore"`), der Dienst startet normal.

### Orientierung: Auto-Rotate (entfernt)

Früher gab es einen `autorotate()`-Schritt, der aus 0/90/180/270° die Drehung mit der
stärksten horizontalen Bänderung (Varianz der Zeilensummen) wählte. Dieser Schritt wurde
**entfernt**, weil er korrekt ausgerichtete Seiten zufällig verdrehte:

- Die Varianz der Zeilensummen ist für eine Seite und ihre **180°-Drehung mathematisch
  identisch** (die Zeilenreihenfolge wird nur umgekehrt). Ebenso für 90° vs. 270°.
- Die Entscheidung „aufrecht vs. Kopfstand" fiel damit allein über den **Fließkomma-Rundungsfehler
  im letzten Bit** — also praktisch per Münzwurf. In einer Stichprobe von 236 Seiten wurden so
  ~22 % gedreht (davon viele auf 180° = Kopfstand).
- Das Signal „horizontale Bänderung = aufrecht" trennt zudem Hoch-/Querformat bei Tabellen,
  Formularen und Rechnungen unzuverlässig.

**Stattdessen:** Die Seitenorientierung übernimmt die OCR-Engine (Document AI), die im
OCR-Schritt robust gegenüber gedrehten Seiten ist. Die per `pypdfium2` gerenderten Quellseiten
sind ohnehin bereits korrekt ausgerichtet (PDF-`/Rotate` wird beim Rendern berücksichtigt). Es
gibt daher **kein** `PREPROCESS_AUTOROTATE`-Flag mehr.
