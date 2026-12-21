# Tasks

## 1. Paperless-Client und Daten

- [x] 1.1 `PaperlessClient.search_documents` um optionale Filter erweitern (Korrespondent, Dokumenttyp, Tags alle, Ausstellungsdatum von/bis) und die Sortierwerte aus D2 erlauben. Prüfen: Tests mit `httpx.MockTransport` prüfen die übergebenen Query-Parameter für jede Kombination und dass ohne Filter das bisherige Verhalten gilt (Empfänger-Liste unverändert).
- [x] 1.2 Archivseite laden (in `app/paperless_sync.py` oder neuem Modul): Seite aus Paperless plus Namen (Korrespondent, Typ, Tags) plus Herkunft aus Lector per Sammelabfrage (D5). Prüfen: Unit-Test mit Attrappe: Namen statt IDs, Herkunft nur bei verknüpften Dokumenten, jüngster Vorgang bei mehreren.

## 2. Oberfläche

- [x] 2.1 Route `GET /archiv` (und Fragment für die Liste, wie bei Empfängern) mit Parametern aus D3, ungültige Werte ignoriert; 404 ohne Paperless-Anbindung; `unavailable.html` bei Paperless-Fehler (D7). Prüfen: Web-Tests für Liste, Suche+Filter, zwei Tags, keine Treffer, Seitenwechsel, 404 ohne Anbindung, Paperless nicht erreichbar.
- [x] 2.2 Vorlagen `archiv.html` und `partials/archiv_rows.html`: Filterleiste, Tabelle (Titel, Korrespondent, Typ, Tags, Datum, Herkunft), Trefferzahl, Seitennavigation, Hinweis bei leerem Ergebnis mit „Filter zurücksetzen“; Seitenleiste über `doc` wie in den übrigen Listen, inkl. Tastatur und ohne JavaScript als eigene Seite. Prüfen: Web-Test „Aus dem Archiv öffnen“ (Seitenleiste, Filter bleiben, `doc` in der Adresse); manueller Blick in Hell- und Dunkelmodus und Handybreite.
- [x] 2.3 Navigation: „Dokumente“ → „Eingang“, „Archiv“ nur bei Paperless-Anbindung (D6); Seitentitel des Eingangs angepasst. Prüfen: Web-Test für Navigation mit und ohne Anbindung; `feature-documentation/ui-texte.md` angepasst.
- [x] 2.4 Doku: neue `feature-documentation/paperless-integration/archiv.md`, Verweis in `feature-documentation/README.md` und `paperless-integration/dokumentansicht.md`. Prüfen: Dateien vorhanden und verlinkt.

## 3. Prämisse und Abschluss

- [x] 3.1 `PRODUCT.md` (Positioning, Principles) und `CLAUDE.md` (Kernprinzip, Projektstatus): Lector ist die einzige Oberfläche im Alltag, Paperless ist Backend; Hinweis, dass das Bearbeiten mit `metadaten-pflege` folgt. Prüfen: `rg -n "Details und Pflege" PRODUCT.md CLAUDE.md` findet die alte Formulierung nicht mehr als Ziel.
- [x] 3.2 Gesamtprüfung: `uv run pytest -q`, `uv run ruff check app tests`; `prd/PROGRESS.md` ergänzt; `graphify update .`.
- [x] 3.3 Rollout: Merge, Image-Build, Komodo; im Browser Archiv öffnen, nach einem Dokument suchen, das nie durch Lector lief, Seitenleiste öffnen. Ergebnis in `prd/PROGRESS.md`. — *Erledigt 2026-12-21: Image aus Merge `3a6b985` ausgerollt. Archiv zeigt 1653 Dokumente; Suche „Versicherung“ bis 31.12.2023 ergibt 180 Treffer; Seitenleiste mit Vorschau öffnet über `doc`; Hell- und Dunkelmodus in Ordnung. Auf Handybreite ragt die Korrespondenten-Auswahl über den Rand, und die Tabelle scrollt seitlich; Titelspalte bei breitem Fenster sehr schmal.*

## Workflow follow-up

- Nach dem Rollout Change archivieren (`/opsx:archive`).
- Nächster Change: `metadaten-pflege`.
