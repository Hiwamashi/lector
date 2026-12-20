# Proposal

## Why

Neue Prämisse: Im Alltag nutzt man nur noch Lector, Paperless ist nur noch Backend (Entscheidung
vom 2026-12-20). Heute findet man in Lector aber nur Dokumente, die als Vorgang durch die
Veredelung liefen, oder solche, die über Rechnungen und Empfänger erreichbar sind. Was über die
Mail-Abholung von Paperless, dessen eigenen Upload oder aus der Zeit vor Lector kam, ist in Lector
nicht auffindbar. Wer ein Dokument sucht, muss nach Paperless wechseln. Dieser Change schließt die
Lücke lesend; das Bearbeiten folgt in `metadaten-pflege`.

## What Changes

- Neuer Bereich **Archiv**: Liste aller Paperless-Dokumente, die Lectors Zugang lesen darf, mit
  Volltextsuche, Filtern (Korrespondent, Dokumenttyp, Tags, Zeitraum), Sortierung und Seiten.
  Ein Eintrag öffnet die bestehende Dokumentansicht als Seitenleiste, wie in den übrigen Listen.
- Navigation: Der bisherige Punkt „Dokumente“ (Lector-Vorgänge) heißt künftig **Eingang**, daneben
  steht **Archiv**. Die Startseite bleibt der Eingang; Adressen ändern sich nicht.
- Ein Archiv-Eintrag zeigt, ob das Dokument aus einem Lector-Vorgang stammt, und führt dorthin.
- Prämisse festschreiben: `PRODUCT.md` und `CLAUDE.md` beschreiben Lector als einzige Oberfläche
  im Alltag und Paperless als Backend. Die Grenze „lesend“ bleibt bis `metadaten-pflege` bestehen
  und wird dort geändert.

## Capabilities

### New Capabilities

- `dokument-archiv`: Suchen, Filtern und Durchblättern aller Paperless-Dokumente in Lector.

### Modified Capabilities

- `paperless-dokumentansicht`: Die Seitenleiste öffnet sich auch aus dem Archiv; die Liste der
  Bereiche, aus denen sie sich öffnet, wird um das Archiv ergänzt.

## Impact

- Code: `app/paperless.py` (Suche mit Filtern, Stammdatenlisten für die Filter),
  `app/paperless_sync.py` (Archivseite laden), `app/main.py` (Routen `/archiv` und Fragment),
  neue Vorlagen, `app/templates/base.html` (Navigation), `app/static/app.js` (Seitenleiste für
  die neue Liste, falls nötig).
- Doku: neue `feature-documentation/paperless-integration/archiv.md`, `PRODUCT.md`, `CLAUDE.md`,
  `prd/PROGRESS.md`.
- Keine neue Konfiguration: Das Archiv gibt es, sobald die Paperless-Anbindung konfiguriert ist,
  wie bei der Dokumentansicht. Keine Änderung an App-Schnittstelle oder iOS (folgt in
  `app-schnittstelle-alltag`).
