# Design

## Context

`preprocess_page` (`app/preprocessing.py`) liefert je Seite `PreparedPage(visible, ocr)`. Heute
läuft zuerst `deskew` (Winkel aus `cv2.minAreaRect` über alle Otsu-Textpixel, Drehung bis ±45°),
danach entsteht aus dem gedrehten Bild die OCR-Eingabe (`enhance_contrast`, Graustufen + CLAHE).
Warum der Schätzer bei unregelmäßigem Layout falsche Winkel liefert: siehe proposal.md, Why.

`chunk_fingerprint` (`app/pipeline.py`) bindet bewahrte Blockergebnisse an Dateiprüfsumme,
Blockgrenzen, `str(bool(settings.preprocess_deskew))`, `str(bool(settings.preprocess_contrast))`,
`PDF_RENDER_DPI` und `adapter.identity`. Bewahrte Blöcke verfallen nach
`CHUNK_CACHE_RETENTION_DAYS` (Standard 7) und werden bei abgeschlossenen Vorgängen entfernt.

`Settings` nutzt `extra="ignore"`: Unbekannte Umgebungsvariablen werden ohne Meldung übergangen.
Beim Entfernen von `PREPROCESS_AUTOROTATE` wurde das genauso gehandhabt.

## Goals / Non-Goals

**Goals:**
- Lector verändert die Geometrie einer Seite nicht mehr. Was gerendert wird, geht unverändert als
  sichtbare Ebene ins PDF.
- Bestehende Installationen mit `PREPROCESS_DESKEW` in der Compose-Datei starten ohne Anpassung.
- Kein toter Code: Schätzer, Drehung, Schalter und ihre Tests verschwinden vollständig.

**Non-Goals:**
- Kein Ersatz-Schätzer (Hough, Projektionsprofil) und keine Erkennung „digital vs. gescannt".
  Beides wurde in der Erkundung erwogen und verworfen, weil alle Eingangswege gerade liefern.
- Keine Nachbearbeitung bereits in Paperless liegender Dokumente.
- Keine Änderung an `PREPROCESS_CONTRAST` oder an der Rasterung (`PDF_RENDER_DPI`).

## Decisions

**D1: Deskew ersatzlos entfernen statt Standard auf `false`.**
`preprocess_page` wird zu: `visible = img`, `ocr = enhance_contrast(img) if PREPROCESS_CONTRAST
else img`. `estimate_skew_angle` und `deskew` entfallen.
Verworfen: Schalter behalten und auf `false` setzen. Das ließe einen bekannt fehlerhaften Schätzer
im Code, und wer ihn wieder einschaltet, holt sich den Fehler zurück.
Verworfen: Schätzer härten (Winkelobergrenze, robusteres Verfahren). Das ist Aufwand ohne Nutzen
für die vorhandenen Eingangswege.

**D2: Geometrie-Gleichheit bleibt strukturell gesichert.**
Beide Bilder stammen aus demselben Eingangsbild. CLAHE ändert nur Pixelwerte. Damit ist die
Deckungsgleichheit von Textlayer und sichtbarer Ebene ohne eigenen Drehschritt gegeben. Der
`PreparedPage`-Typ bleibt erhalten, damit Pipeline und Adapter-Vertrag unverändert bleiben.

**D3: `PREPROCESS_DESKEW` wird stillschweigend ignoriert.**
Das Feld verschwindet aus `Settings`. Durch `extra="ignore"` startet ein Dienst mit gesetzter
Variable normal.
Verworfen: Startwarnung „Variable wird nicht mehr ausgewertet". Dafür gibt es im Projekt kein
Muster (auch nicht für `PREPROCESS_AUTOROTATE`), und eine Liste veralteter Variablen müsste
gepflegt werden. Ein Hinweis in der Doku (konfiguration.md, PROGRESS.md) genügt.

**D4: Der Deskew-Schalter fällt aus dem Chunk-Fingerabdruck.**
Das Element `str(bool(settings.preprocess_deskew))` wird aus `parts` gestrichen. Dadurch ändern
sich alle Fingerabdrücke, und bewahrte Blöcke aus der Zeit vor dem Update werden einmalig nicht
wiederverwendet. Bei Blöcken aus Läufen mit Deskew ist das sogar nötig, weil sich die OCR-Eingabe
geändert hat. Bei Läufen ohne Deskew kostet es einen unnötigen Neu-Aufruf.
Verworfen: Ein festes `"False"` an der alten Stelle, damit Fingerabdrücke aus Läufen ohne Deskew
gültig bleiben. Der Nutzen ist minimal (nur Vorgänge, die gerade mitten in einer Retry-Kette
hängen, und Standard war `true`), und ein konstantes Element ohne Bedeutung verwirrt
spätere Leser.

## Risks / Trade-offs

- [Ein Eingang aus einer fremden Quelle (z. B. Handyfoto ohne App, Flachbettscanner ohne
  Begradigung) bleibt schief] → Document AI erkennt leicht schiefen Text zuverlässig. Der
  Textlayer folgt den Token-Boxen auf dem unveränderten Bild und liegt daher über dem Text. Nur die
  Optik leidet. Tritt das häufiger auf, wäre ein eigener Change mit robustem Schätzer und
  Winkelobergrenze nötig.
- [Einmaliger Verlust bewahrter Blöcke beim Update (D4)] → Betrifft nur Vorgänge, die beim
  Update in einer Retry-Kette stecken. Kosten: einmal die Seiten dieser Blöcke bei Document AI.
- [Leicht geänderte OCR-Eingabe bei Seiten, die bisher um kleine Winkel gedreht wurden] →
  Gewollt. Bei den betroffenen, eigentlich geraden Seiten verbessert sich die Erkennung eher.

## Migration Plan

1. Image bauen und auf dem NAS ausrollen wie üblich. Die Compose-Datei muss nicht angepasst
   werden.
2. Optional `PREPROCESS_DESKEW` aus der NAS-Compose-Datei entfernen.
3. Abnahme: einen E-Mail-Ausdruck als PDF einwerfen (z. B. das Original von #1613 aus
   `processed`) und in Paperless prüfen, dass Seite 1 gerade ist und die Textmarkierung sitzt.
4. Rollback: vorheriges Image-Tag starten. Es gibt keine Datenbank- oder Formatänderung.
