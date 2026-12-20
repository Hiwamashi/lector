# Design

## Context

Siehe proposal.md (Why). Vorhanden und wiederverwendbar:

- `PaperlessClient.search_documents` (`app/paperless.py`): eine Seite von `/api/documents/` mit
  `page`, `page_size`, `ordering`, `query` (Volltext) und einem Custom-Field-Filter; liefert
  `DocumentPage` mit Gesamtzahl. Stammdaten-Namen über `correspondent_map`, `document_type_map`,
  `tag_map` mit prozessweitem Namens-Cache (`NAME_CACHE_TTL` in `app/paperless_sync.py`).
- Die Empfänger-Liste (`/empfaenger`, `recipients.html`, `partials/recipient_rows.html`) ist das
  Muster für eine seitenweise Paperless-Liste mit Seitenleiste (`panel_aside.html`,
  `panel_kind="paperless"`, Dokument in der Adresse).
- `sync.view_enabled` steuert heute, ob die Dokumentansicht existiert (Paperless-Anbindung
  konfiguriert).
- Die Verknüpfung Vorgang → Paperless-Dokument steht in `documents.paperless_id`
  (`scan-paperless-verknuepfung`).

## Goals / Non-Goals

**Goals:**
- Lesendes Archiv aller Paperless-Dokumente mit Suche, Filtern, Sortierung, Seiten und Seitenleiste.
- Prämisse in `PRODUCT.md` und `CLAUDE.md` festschreiben.

**Non-Goals:**
- Kein Bearbeiten (folgt in `metadaten-pflege`), keine Änderung der Grenze „lesend“ in
  `PRODUCT.md` über die Prämisse hinaus.
- Kein Spiegel oder Index in SQLite; Paperless bleibt die Quelle, jede Seite wird frisch gelesen.
- Keine API für die App (folgt in `app-schnittstelle-alltag`).
- Keine Filter nach Custom Fields, Speicherpfad oder Eigentümer.

## Decisions

**D1 Suche und Filter direkt an Paperless.**
`search_documents` bekommt optionale Filter: `correspondent__id__in`, `document_type__id__in`,
`tags__id__all`, `created__date__gte` / `created__date__lte`. Volltext über `query` wie bisher.
Paperless filtert, sortiert und zählt; Lector reicht nur durch. *Alternative:* eigener Index in
SQLite; verworfen, weil er Paperless spiegeln müsste und bei Änderungen in Paperless veraltet.

**D2 Sortierung als feste Auswahl.**
`-created` (Standard), `created`, `-added`, `title`. Bei aktiver Volltextsuche bleibt die
gewählte Sortierung maßgeblich (keine Relevanz-Sortierung), damit sich die Liste vorhersagbar
verhält. *Alternative:* Relevanz bei Suche; zurückgestellt, weil Paperless die Relevanz nur im
Suchmodus liefert und das Verhalten zwischen „mit“ und „ohne Suche“ sonst springt.

**D3 Seitengröße 50, Zustand in der Adresse.**
`/archiv?q=&korrespondent=&typ=&tag=&tag=&von=&bis=&sort=&page=&doc=`. `doc` öffnet die
Seitenleiste wie bei Rechnungen und Empfängern. Mehrere `tag`-Parameter für mehrere Tags.
Ungültige Werte (unbekannte ID, falsches Datum) werden ignoriert, statt einen Fehler zu zeigen.

**D4 Filterauswahl aus den Namenslisten.**
Die Auswahllisten für Korrespondent, Dokumenttyp und Tags kommen aus `correspondent_map`,
`document_type_map`, `tag_map` (gecacht). Korrespondent und Dokumenttyp als Einzelauswahl, Tags als
Mehrfachauswahl; ohne Node-Buildchain als native `<select multiple>` bzw. Häkchenliste.

**D5 Herkunft aus Lector per Sammelabfrage.**
Für die IDs der aktuellen Seite holt Lector in einer Abfrage die zugehörigen Vorgänge
(`documents.paperless_id IN (…)`) und zeigt bei Treffern einen Hinweis mit Link auf
`/documents/{id}`. Bei mehreren Vorgängen zu einem Dokument gilt der jüngste.

**D6 Navigation.**
„Dokumente“ heißt „Eingang“ (gleiche Adresse `/`), „Archiv“ steht direkt daneben und erscheint nur
bei `view_enabled`. Seitentitel und Überschrift des Eingangs passen sich an.

**D7 Fehlerfall.**
`httpx.HTTPError` beim Laden des Archivs führt zur bestehenden Seite `unavailable.html` mit dem
Hinweis „Paperless ist nicht erreichbar“, analog zu Rechnungen und Empfängern.

## Risks / Trade-offs

- [Volltextsuche in Paperless ist langsam bei großen Beständen] → Seitengröße 50, Suche erst beim
  Absenden des Formulars, kein Suchen bei jedem Tastendruck.
- [Viele Tags machen die Mehrfachauswahl unhandlich] → Liste alphabetisch; eine durchsuchbare
  Auswahl kann später kommen.
- [Umbenennen „Dokumente“ → „Eingang“ irritiert kurz] → Adresse bleibt gleich; Hinweis in PROGRESS.

## Migration Plan

Normaler Merge, Image-Build, Rollout über Komodo. Keine Datenmigration. Rücknahme über das vorige
Image.
