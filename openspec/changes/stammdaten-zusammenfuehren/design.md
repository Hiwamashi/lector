# Design

## Context

Motivation und Umfang: `proposal.md`. Anforderungen: `specs/`.

Ausgangslage:

- `korrespondenten-zusammenfuehren` ist im Einsatz. Die Bausteine sind:
  - `app/correspondent_merge.py`: Dienst, Sperre, Protokoll, Rückgängig, Superuser-Prüfung.
  - `app/correspondent_candidates.py`: Namensvergleich.
  - `app/correspondent_llm.py`: KI-Bewertung.
  - Drei Tabellen `correspondent_*`, die Routen unter `/archiv/korrespondenten` und zwei
    Templates.
- **Paperless-ngx v3.6.2 (Quelltext):**
  - Tags bilden eine Hierarchie (`tn_parent`, `on_delete=CASCADE`, höchstens 5 Ebenen). Wer ein
    Tag löscht, löscht seine Unter-Tags mit.
  - `modify_tags` hängt beim Hinzufügen die Ober-Tags mit an und nimmt beim Entfernen die Unter-Tags
    mit ab.
  - `is_inbox_tag` markiert Posteingangs-Tags.
  - Dokumenttypen verhalten sich wie Korrespondenten: Fremdschlüssel mit `SET_NULL`, Sammeländerung
    `set_document_type`.
- **Lector verwendet über die Konfiguration** den Dokumenttyp `PAPERLESS_INVOICE_DOCTYPE` (Standard
  „Rechnung“) und die Tags `SEVDESK_TAG`, `TAG_SEVDESK_DONE` und `TAG_PAID`. Sonst speichert Lector
  keine Dokumenttyp- oder Tag-Namen dauerhaft. Es gibt nur den Namenscache in
  `app/paperless_sync.py`.

## Goals / Non-Goals

**Goals:**

- Ein Ablauf für drei Arten, ohne das Verhalten bei Korrespondenten zu ändern.
- Nichts geht still verloren: weder Unter-Tags noch der Posteingang noch Lectors eigene Tags und
  Dokumenttypen.

**Non-Goals:**

- Speicherpfade und Custom Fields.
- Tags in der Hierarchie verschieben.
- Schnittstelle unter `/api/v1` und iOS-App.

## Decisions

**D1 – Art als Parameter.** Eine Beschreibung je Art (`MasterKind`) bündelt:

- Paperless-Pfad (`correspondents`, `document_types`, `tags`).
- Dokumentfilter (`correspondent__id`, `document_type__id`, `tags__id__all`).
- Sammeländerung (`set_correspondent`, `set_document_type`, `modify_tags`).
- Felder der Einstellungen für Rückgängig.
- Name des Namenscaches.
- Haken für Lectors eigene Daten. Nur Korrespondenten benennen Rechnungen um.

Der Dienst bekommt die Art beim Aufruf. Die Module werden umbenannt (`app/masterdata_merge.py`,
`app/masterdata_candidates.py`, `app/masterdata_llm.py`); die alten Namen bleiben als dünne
Weiterleitung, damit bestehende Imports und Tests unverändert laufen. Verworfen: drei Kopien des
Dienstes, weil Fehlerbehandlung und Rückgängig dreifach zu pflegen wären.

**D2 – Paperless-Aufrufe.**

- Lesen: `GET /api/document_types/?full_perms=true`, `GET /api/tags/?full_perms=true`.
- Sammeländerungen:
  - `set_document_type` mit `{"document_type": id}`.
  - `modify_tags` mit `{"add_tags": [ziel], "remove_tags": [quelle]}`.
  - Beide laufen asynchron wie `set_correspondent`, Lector wartet auf den Auftrag.
- Löschen wie bisher über `DELETE /api/<pfad>/{id}/`.

**Befund 1.1 (Quelltext v3.6.2):**

- `TagSerializer` liefert `id`, `name`, `color`, `match`, `matching_algorithm`, `is_insensitive`,
  `is_inbox_tag`, `document_count`, `owner`, `permissions` sowie `parent` (ID des Ober-Tags,
  schreibbar, `null` erlaubt) und `children` (verschachtelte Tag-Objekte). Die Liste
  `/api/tags/` enthält alle Tags, nicht nur die obersten. Unter-Tags erkennt Lector an einer
  nicht leeren `children`-Liste oder daran, dass ein anderes Tag `parent` auf dieses Tag setzt.
- `DocumentTypeSerializer` liefert dieselben Felder wie Korrespondenten.
- `modify_tags` verlangt beide Parameter `add_tags` und `remove_tags` (Listen von IDs, auch
  leer). `set_document_type` verlangt `document_type` (ID oder `null`).
- Dokumentfilter: `document_type__id`, `tags__id` (exakt) und `tags__id__all`.

**D3 – Tags zusammenführen.** Je wegfallendem Tag protokolliert Lector vor dem Ändern:

- die Dokumente mit dem Tag,
- die Teilmenge davon, die den bleibenden Tag schon trägt (`had_target`).

Danach folgen eine Sammeländerung mit `add_tags=[ziel]` und `remove_tags=[quelle]`, das Warten auf
den Auftrag, das Nachzählen und das Löschen. Eine Quelle mit Unter-Tags lehnt Lector vor jedem
Schreiben ab.

Für Posteingangs-Tags gilt: Ist die Quelle ein Posteingangs-Tag, muss das Ziel auch eines sein.
Sonst lehnt Lector ab.

Die Rückfrage nennt die Ober-Tags des Ziels, weil Paperless sie mit anhängt.

**D4 – Rückgängig für Tags.**

1. Das Tag mit den gespeicherten Einstellungen neu anlegen. Das Ober-Tag nur setzen, wenn es noch
   existiert, sonst auf oberster Ebene anlegen und das Ergebnis vermerkt es.
2. Es allen protokollierten Dokumenten wieder anhängen.
3. Den bleibenden Tag nur bei Dokumenten außerhalb von `had_target` abnehmen.

Hat der bleibende Tag inzwischen Unter-Tags, nimmt Lector ihn nicht ab. `remove_tags` würde sonst
auch die Unter-Tags von diesen Dokumenten entfernen. Das Ergebnis nennt die übersprungenen
Dokumente. Mit angehängte Ober-Tags bleiben, ebenfalls mit Hinweis.

**D5 – Geschützte Einträge.** Die Namen aus `PAPERLESS_INVOICE_DOCTYPE`, `SEVDESK_TAG`,
`TAG_SEVDESK_DONE` und `TAG_PAID` vergleicht Lector ohne Rücksicht auf Groß- und Kleinschreibung.
Ein geschützter Eintrag als Quelle wird in Vorschau und Ausführung mit Begründung abgelehnt. Die
Seite markiert ihn mit „von Lector verwendet“, und die Vorbelegung macht ihn zum bleibenden Eintrag.

**D6 – Kandidaten und KI je Art.**

- **Namensvergleich:** dieselbe Funktion. Die Liste der Rechtsformen greift nur bei
  Korrespondenten.
- **KI-Prompt:** nennt die Art.
  - Bei Tags heißt „gleich“: dieselbe Bedeutung, Schreibvariante oder ein Name mit angehängtem
    Begründungstext eines Werkzeugs.
  - Verwandte, aber verschiedene Begriffe gelten als „verschieden“, etwa „lebensmittel“ und „rewe“.
  - Bei Tags mit Begründungstext soll der Vorschlag für `keep_id` auf den sauberen Namen fallen.
- **Schalter:** `FEATURE_CORRESPONDENT_LLM` gilt für alle Arten. Lector benennt ihn nicht um, damit
  vorhandene Konfiguration gültig bleibt.

**D7 – Tabellen.** `correspondent_merges` und `correspondent_not_duplicates` bekommen über
`_MIGRATIONS` eine Spalte `kind TEXT NOT NULL DEFAULT 'correspondent'`. Für Suchläufe kommt
`masterdata_candidate_runs` (Schlüssel `kind`) dazu. Den bisherigen Lauf übernimmt Lector beim
Start als `correspondent`. Die Tabellennamen bleiben, weil Umbenennen in SQLite eine Kopie
bräuchte und nichts gewinnt.

**D8 – Web.**

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/archiv/stammdaten` | Weiterleitung auf `/archiv/stammdaten/korrespondenten` |
| GET | `/archiv/stammdaten/{art}` | Seite mit Reitern; `art` ist `korrespondenten`, `dokumenttypen` oder `tags` |
| POST | `/archiv/stammdaten/{art}/suchen` | Suche |
| GET, POST | `/archiv/stammdaten/{art}/zusammenfuehren` | Rückfrage und Ausführen |
| POST | `/archiv/stammdaten/{art}/ablehnen` | Gruppe ausblenden |
| POST | `/archiv/stammdaten/{art}/ablehnungen/{key}/zuruecknehmen` | Ausblendung zurücknehmen |
| POST | `/archiv/stammdaten/{art}/protokoll/{id}/rueckgaengig` | Rückgängig |

- **Alte Adressen:** `/archiv/korrespondenten` und GET-Unterpfade leiten mit 301 auf die neue
  Adresse weiter. Die alten POST-Routen entfallen; sie werden nur aus der eigenen Seite aufgerufen.
- **Rückgängig:** Ein Protokolleintrag wird nur unter seiner eigenen Art rückgängig gemacht. Eine
  falsche Art ergibt 404.
- **Templates:** Die vorhandenen werden um Reiter und Art erweitert. Bei Tags zeigt jede Zeile die
  Farbe und, falls vorhanden, Ober-Tag und Posteingang.
- **Archiv:** Der Link heißt künftig „Stammdaten zusammenführen“.

## Risks / Trade-offs

- [Paperless hängt Ober-Tags des Ziels an] → Rückfrage nennt sie. Rückgängig nimmt sie nicht ab,
  das Ergebnis nennt das.
- [Bleibender Tag bekommt nach dem Zusammenführen Unter-Tags] → Rückgängig überspringt das Abnehmen
  und nennt die Dokumente.
- [KI hält verwandte Tags für gleich] → Wie bisher entscheidet nur der Nutzer. Der Prompt grenzt
  Bedeutungsgleichheit ausdrücklich ab.
- [Umbenannte Module] → Weiterleitungsmodule mit den alten Namen. Die Tests der Korrespondenten
  laufen unverändert.

## Migration Plan

- Spalte `kind` und neue Tabelle entstehen beim Start. Der bestehende Suchlauf wird übernommen, das
  Protokoll behält seine Einträge als `correspondent`.
- Ausrollen über PR, Image und Komodo.
- Rollback: älteres Image. Die Spalte `kind` und die neue Tabelle allein stören die ältere Version
  nicht. Sobald aber Tags oder Dokumenttypen zusammengeführt oder abgelehnt wurden, stolpert sie:
  - Die alte Merkliste liest Schlüssel mit Präfix (`tag:3,5`) nicht.
  - Das alte Protokoll zeigt Einträge aller Arten unter Korrespondenten.

  Vor einem Rollback deshalb in SQLite die Zeilen mit `kind <> 'correspondent'` aus
  `correspondent_merges` und `correspondent_not_duplicates` sichern und löschen.
- Nach einem Rollback und erneutem Update zeigt der Bereich Korrespondenten den Suchlauf von vor dem
  Rollback, weil die Übernahme einen vorhandenen Lauf nicht überschreibt. Eine neue Suche behebt das.
