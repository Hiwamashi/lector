# Design

## Context

Motivation: siehe proposal.md, „Why“. Messwerte am Vertrag (23 Seiten, Graustufen mit CLAHE, TIFF deflate, lokal ohne Google-Aufruf gemessen):

| Variante | Blöcke (MB) | Ergebnis-PDF |
|---|---|---|
| Heute, 3442 × 4867 px | 54,9 / 24,3 | 158 MB |
| Nur Blöcke mit 10 Seiten | 36,5 / 32,6 / 9,9 | 158 MB |
| Nur JPEG (Qualität 90) im TIFF | 25,1 / 11,4 | 158 MB |
| Lange Kante 2339 px | 15,7 / 6,9 | 45 MB |

Der Speicherbedarf der gerenderten RGB-Seiten sinkt in der letzten Variante von 1156 auf 267 MB.

- `render_pdf` (`app/pages.py`) rendert jede Seite mit `PDF_RENDER_DPI / 72`.
- `DocumentAiAdapter.process` arbeitet in Blöcken nach `page_limit`. Blockindex und Blocklänge sind Schlüssel und Gültigkeitsprüfung des Zwischenspeichers.
- Tests ersetzen `_process_chunk(pages)` als Netzwerkgrenze. Diese Schnittstelle (Seiten hinein, ein `Document` heraus) bleibt bestehen.
- 15 A4-Seiten mit 200 dpi in Graustufen können im Extremfall (reines Rauschen) 58 MB erreichen. Die Renderregel allein genügt deshalb nicht.

## Goals / Non-Goals

**Goals:**

- Für Seiten bis A4 und Seiten mit sichtbarem Text ändert sich das gerenderte Bild nicht.
- Die Größengrenze gehört zum Adapter, wie schon das Seitenlimit.

**Non-Goals:**

- Neue Umgebungsvariablen. Die Grenze gibt die Engine vor, die Mindestgröße folgt aus den bestehenden 200 dpi.
- Bewahren einzelner Teilanfragen eines Blocks.

## Decisions

### D1: Renderauflösung je Seite aus der Bildauflösung

Neue Funktion `_render_scale(page)` in `app/pages.py`:

```
standard = 200 / 72
Anmerkung auf der Seite                              -> standard
Objekte der obersten Ebene (get_objects(max_depth=1)):
  sichtbarer Text, Pfad, Schattierung oder Formular  -> standard
  kein Bild oder Bild ohne verwertbare Fläche        -> standard
nativ   = höchste Bildauflösung der Seite / 72
minimum = 2339 / lange Seitenkante in pt
scale   = min(standard, max(nativ, minimum))
```

- Die Bildauflösung ist `72 * sqrt(Pixelfläche / Bildfläche in pt²)`, die Bildfläche ist die Determinante der Bildmatrix. Das stimmt auch bei gedrehten und schräg platzierten Bildern. Die Bounding-Box wäre dort zu groß und die Auflösung zu niedrig (Befund aus dem Review).
- Anmerkungen wie Stempel oder Freitext zeichnet pdfium mit, sie sind aber keine Seitenobjekte. Seiten mit Anmerkungen gelten deshalb nicht als reine Scanseiten (Befund aus dem Review).
- Unsichtbarer Text ist Text mit Render-Modus 3 (`FPDFTextObj_GetTextRenderMode`). Er muss ignoriert werden: Alle 23 Seiten des Vertrags und Lectors eigene Ergebnisse enthalten ihn. Ein Probelauf mit pypdfium2 5.15.2 ergab für beide 72 dpi und 1654 × 2339 px.
- Bei mehreren Bildern zählt die höchste Auflösung. PDFs mit grobem Hintergrund und feiner Textmaske verlieren so nichts.
- Formulare können eigene Transformationen enthalten. Dort gilt der bisherige Wert statt einer möglicherweise falschen Rechnung.

*Verworfen:* feste Obergrenze für die lange Kante (verschlechtert echte A3- und A2-Scans); Rendern in nativer Auflösung ohne Mindestgröße (ändert auch A4-Scans mit niedriger Auflösung, deren Erkennung heute funktioniert).

### D2: Aufteilung innerhalb des Blocks

Neue Funktion `_split_by_size(pages)` in `app/ocr/documentai.py`:

1. Schnellprüfung: Liegt die Summe der unkomprimierten Bilddaten unter der Grenze, bleibt der Block ungeteilt und wird nicht zusätzlich kodiert.
2. Sonst wird jede Seite einzeln mit `_pages_to_tiff` kodiert und gemessen. Aufeinanderfolgende Seiten werden der Reihe nach zusammengefasst, solange die Summe unter der Grenze bleibt. Die Summe der Einzelgrößen entspricht der Blockgröße (gemessen 54,9 MB in beiden Fällen).

`process` ruft `_process_chunk` je Teil auf, übersetzt jede Antwort mit `document_to_pages` und dem Seitenversatz des Teils und legt erst das zusammengeführte Blockergebnis im Zwischenspeicher ab. Drosselung (`acquire(len(chunk))`), Fortschritt und Blockindex bleiben unverändert.

Die interne Grenze ist `DOCAI_MAX_REQUEST_BYTES = 40_000_000`. Der Abstand zu 41.943.040 Bytes deckt den TIFF-Overhead ab.

*Verworfen:* Blöcke nach Größe statt nach Seitenzahl bilden. Die Blockgrenzen hingen dann von den gerenderten Bytes ab, deren Reproduzierbarkeit laut `chunk_fingerprint` nicht belegt ist. *Verworfen:* JPEG für die OCR-Eingabe. Das verkleinert zwar jeden Block, ändert aber die Erkennungsgrundlage aller Dokumente.

### D3: Einzelne Seite über der Grenze

`_split_by_size` wirft `OcrPermanentError` mit Seitennummer im Dokument, Größe und Grenze. Die Funktion bekommt dafür den Seitenversatz des Blocks. Der bestehende Weg in `_handle_failure` setzt den Vorgang sofort auf `failed`. Die Prüfung läuft vor der ersten Anfrage des Blocks.

### D4: Fingerabdruck

`chunk_fingerprint` nimmt neben `PDF_RENDER_DPI` eine Konstante `PDF_RENDER_REGEL` aus `app/pages.py` auf. Sie wird erhöht, sobald sich die Regel aus D1 ändert. Die Aufteilung aus D2 gehört nicht hinein, weil die Engine dieselben Seitenbilder sieht.

## Risks / Trade-offs

- [Die Texterkennung liefert bei kleinerem Seitenbild schlechtere Ergebnisse] → Die Mindestgröße entspricht A4 bei 200 dpi, also der Größe, mit der normale A4-Scans heute laufen. Abnahme am Vertrag.
- [Scheitert die zweite Teilanfrage eines Blocks, wird die erste beim Wiederholen erneut bezahlt] → Betrifft nur aufgeteilte Blöcke und höchstens 14 Seiten je Versuch; der Aufwand für ein feineres Bewahren lohnt nicht.
- [Scans mit weißem Hintergrundrechteck oder Formular-Hülle gelten nicht als reine Scanseite] → Sie laufen wie bisher mit 200 dpi, D2 fängt zu große Blöcke ab. Das Ergebnis-PDF bleibt dann groß.
- [Zusätzliche Kodierung bei großen Blöcken] → gemessen unter 2 s für den ganzen Vertrag, nur wenn die Schnellprüfung nicht greift.

## Migration Plan

1. Merge, Image-Build und Rollout über Komodo wie üblich. Keine Datenmigration.
2. Bewahrte Blöcke aus der Zeit davor passen nicht mehr und werden bei einem Wiederholversuch einmalig neu erkannt.
3. Den Vertrag neu hochladen. Gescheiterte Vorgänge zählen nicht für den Dublettenschutz (`find_by_hash_active`).

Rollback: vorheriges Image; es gibt keine Datenänderung, die zurückgenommen werden müsste.
