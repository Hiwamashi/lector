# Archiv: alle Paperless-Dokumente in Lector

**Module:** `app/main.py` (`_archive_context`, Routen `/archiv` und `/fragment/archiv`,
`_archive_enabled`), `app/paperless_sync.py` (`list_archive`, `ARCHIVE_SORTS`,
`ARCHIVE_PAGE_SIZE`), `app/paperless.py` (`search_documents` mit Filtern), `app/repository.py`
(`latest_document_ids_by_paperless`), `app/models.py` (`ArchiveRow`, `ArchivePage`), Templates
`archive.html`, `partials/archive_rows.html`, `partials/panel_aside.html`, `base.html` (Navigation);
`app/static/app.css` (Abschnitt „Archiv“).

## Zweck

Seit der Entscheidung vom 2026-12-20 gilt: Im Alltag nutzt man nur Lector, Paperless ist das Backend.
Das Archiv macht deshalb **alle** Dokumente auffindbar, die Lectors Paperless-Zugang lesen darf, auch
die aus der Mail-Abholung von Paperless, dessen eigenem Upload oder der Zeit vor Lector. Es ist rein
lesend. Bearbeiten ist in der Dokumentansicht mit `metadaten-pflege` umgesetzt, siehe [metadaten-pflege.md](metadaten-pflege.md).

## Freischaltung

Wie die Dokumentansicht: `PAPERLESS_URL` und `PAPERLESS_TOKEN` gesetzt
(`PaperlessSync.view_enabled`). Sonst zeigt die Navigation kein „Archiv“, und `/archiv` sowie
`/fragment/archiv` antworten mit 404. Es gibt keine eigene Einstellung.

## Navigation

Der frühere Punkt „Dokumente“ (Lector-Vorgänge) heißt **Eingang** (Adresse `/` unverändert, auch der
Seitentitel). „Archiv“ steht daneben (Jinja-Global `archive_enabled(request)`).

## Adresse und Parameter

`GET /archiv?q=&korrespondent=&typ=&tag=&tag=&von=&bis=&sort=&page=&doc=`

| Parameter | Bedeutung |
|---|---|
| `q` | Volltext (Titel und Inhalt), wird bei Paperless als `query` gesucht |
| `korrespondent`, `typ` | je eine Paperless-ID (`correspondent__id__in`, `document_type__id__in`) |
| `tag` (mehrfach) | alle gewählten Tags müssen gesetzt sein (`tags__id__all`) |
| `von`, `bis` | Ausstellungsdatum `YYYY-MM-DD`, beide Grenzen inklusive (`created__date__gte/lte`) |
| `sort` | `-created` (Standard), `created`, `-added`, `title`; gilt auch bei Volltextsuche (keine Relevanz-Sortierung) |
| `page` | Seite, 50 Dokumente je Seite |
| `doc` | Paperless-ID für die Seitenleiste |

Ungültige Werte (unbekannte ID, falsches Datum, unbekannte Sortierung, `page=abc`) werden verworfen
statt als Fehler gezeigt. Liegt `page` hinter dem Ende (Paperless antwortet 404), zeigt das Archiv
Seite 1. Pager, Fragment-Adresse und Formular tragen genau die wirksamen Filter; der Standard
(`sort=-created`) bleibt aus der Adresse heraus.

## Ablauf

`PaperlessSync.list_archive` liest eine Seite über `PaperlessClient.search_documents` (Paperless
filtert, sortiert und zählt), löst Korrespondent, Dokumenttyp und Tags über die gecachten Namenslisten
auf (`_names`, siehe [dokumentansicht.md](dokumentansicht.md)) und holt die **Herkunft** in einer
Sammelabfrage: `documents.paperless_id IN (…)`, bei mehreren Vorgängen zu einem Dokument der jüngste
(höchste ID). Treffer bekommen den Link „Aus Lector“ auf `/documents/{id}`. Es gibt keinen Spiegel in
SQLite; jede Seite wird frisch gelesen.

Die Auswahllisten der Filter (Korrespondent, Dokumenttyp als Einzelauswahl, Tags als Häkchenliste in
einem einklappbaren `<details>`) kommen aus denselben Namenslisten, alphabetisch.

## Seitenleiste

Wie in den übrigen Listen: Zeilen tragen `data-panel-url` (`/fragment/paperless/{id}`) und
`data-page-url`, der Titel ist ein echter Link auf `/paperless/{id}` (ohne JavaScript eigene Seite),
`?doc=` öffnet die Leiste serverseitig (`_list_panel_context`). Tastatur (`j`/`k`/Pfeile/`Esc`/`Enter`)
und Verlauf übernimmt `app/static/app.js` unverändert; es gibt keinen Archiv-eigenen Code in der Datei.
Ein Wechsel des Filters (Formular, Pager) lädt die Seite neu und schließt die Leiste; Öffnen, Wechseln
und Schließen der Leiste ändern nur `doc` und lassen die Filter stehen. Die Tabelle trägt
`data-fragment="/fragment/archiv?…"`, damit der Live-Abgleich (SSE) die Zeilen wie bei den Empfängern
nachlädt.

## Fehlerfälle

`httpx.HTTPError` beim Laden läuft in den bestehenden Handler (`unavailable.html`, „Paperless ist
derzeit nicht erreichbar“, 503; Fragmente bekommen den Kurzhinweis). Der Eingang bleibt bedienbar.
Keine Treffer: „Keine Dokumente gefunden.“ mit „Filter zurücksetzen“, wenn ein Filter gesetzt ist.

## Tests

`tests/test_archiv.py`: Query-Parameter von `search_documents` je Filter und ohne Filter,
`list_archive` (Namen, Herkunft nur bei verknüpften Dokumenten, jüngster Vorgang, verworfene
IDs, Seite hinter dem Ende), Routen (Liste, Suche mit Filter, zwei Tags, keine Treffer, Seitenwechsel,
`doc`/Seitenleiste, Fragment, 404 ohne Anbindung, 503 bei Paperless-Fehler) und Navigation.
