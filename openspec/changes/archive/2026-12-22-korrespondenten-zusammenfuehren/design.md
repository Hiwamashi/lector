# Design

## Context

Motivation und Umfang: `proposal.md`. Anforderungen: `specs/korrespondenten-zusammenfuehren/spec.md`.

Ausgangslage im Code:

- `app/paperless.py` liest Korrespondenten nur als `{id: name}` (`correspondent_map`) und legt
  sie mit `matching_algorithm: 0` an (`create_correspondent`). Ändern, Löschen, Zähler, Einstellungen
  und Sammeländerungen von Dokumenten fehlen. Fehler laufen über `PaperlessError` und
  `PaperlessFieldError`, Paging über `_paged`.
- Die KI-Anbindung `app/recipient_llm.py` spricht die Anthropic-API per httpx an: Tool-Use mit
  erzwungenem Tool, Systemblock mit Cache, drei Versuche mit Backoff, Tests über `MockTransport`.
  Prompt und Tool sind auf Empfänger zugeschnitten.
- Lector speichert Korrespondenten nur als **Namen** in `paperless_invoices.correspondent`; darauf
  bauen `correspondent_context_history`, `context_classification` und der SevDesk-Abgleich auf.
  Fremdschlüssel auf Korrespondenten gibt es nicht.
- Stammdaten-Namen liegen in einem Prozess-Cache (`_names`, TTL 600 s) in `app/paperless_sync.py`.
- Schema: `SCHEMA` in `app/db.py` mit `CREATE TABLE IF NOT EXISTS`; Spalten-Nachträge über
  `_MIGRATIONS`.
- Bestätigungen im Web: `data-confirm` mit `window.confirm` und Hidden-Feld `bestaetigt=1`, ohne
  JavaScript eine Rückfrageseite vom Server.
- Bestand: 282 Korrespondenten; der reine Namensvergleich findet nur eine bis zwei Gruppen.

## Goals / Non-Goals

**Goals:**

- Dubletten finden, die man von Hand übersieht, ohne dass die KI etwas ändert.
- Zusammenführen so, dass ein Abbruch in der Mitte nichts verliert und alles rückgängig zu machen
  ist.
- Lectors eigene Auswertungen (Kontext-Historie, Auswahl, Filter) stimmen sofort danach.

**Non-Goals:**

- Schnittstelle unter `/api/v1` und iOS-App. Das Zusammenführen ist eine seltene Pflegearbeit am
  Schreibtisch; die Schnittstelle kann später folgen.
- Paperless-Regeln, Workflows, Mail-Regeln und gespeicherte Ansichten anpassen.
- Ein Hintergrundauftrag für die Suche (siehe D6).
- Live-Ereignisse je umgehängtem Dokument.

## Decisions

**D1 – Paperless-Aufrufe.** Neue Methoden in `PaperlessClient`:

- `list_correspondents_full()`: `GET /api/correspondents/?full_perms=true` über `_paged`, mit
  `id`, `name`, `document_count`, `match`, `matching_algorithm`, `is_insensitive`, `owner`,
  `permissions`.
- `document_ids_for_correspondent(id)`: `GET /api/documents/?correspondent__id=<id>&fields=id` über
  `_paged`.
- `set_correspondent(doc_ids, id)`: `POST /api/documents/bulk_edit/` mit
  `method: set_correspondent`. Bei mehr als 500 Dokumenten in Blöcken.
- `create_correspondent_full(snapshot)` und `delete_correspondent(id)`.

Verworfen: jedes Dokument einzeln per PATCH. Das sind bei großen Einträgen Hunderte Aufrufe, jeder
mit eigenem Verlaufseintrag in Paperless. Die Sammeländerung ist eine Operation und in Paperless
seit Langem vorhanden.

**Befund 1.1 (Quelltext Paperless-ngx v3.6.2):**

- `POST /api/documents/bulk_edit/` mit `{"documents": [...], "method": "set_correspondent",
  "parameters": {"correspondent": <id>}}` läuft **asynchron**. Paperless prüft Rechte (403 „Insufficient
  permissions“) und Parameter (400), reiht einen Celery-Auftrag ein und antwortet mit
  `{"result": "OK", "task_id": "…"}`.
- Lector wartet deshalb nach jeder Sammeländerung auf den Auftrag: `GET /api/tasks/?task_id=<id>`
  bis `SUCCESS` oder `FAILURE`, höchstens 60 s, danach gilt es als Fehler. Erst dann zählt es die
  Dokumente des wegfallenden Eintrags neu (D2).
- Dokumentfilter: `correspondent__id` und `id__in` sind vorhanden (`ID_KWARGS`).
- `DELETE /api/correspondents/{id}/` löscht. Die Dokumente bekommen dabei `correspondent = NULL`
  (`on_delete=SET_NULL`). Das bestätigt die Reihenfolge in D2.
- Felder der Korrespondenten: `id`, `name`, `match`, `matching_algorithm`, `is_insensitive`,
  `document_count`, `owner`, `permissions` (mit `full_perms=true`), beim Anlegen
  `set_permissions`.

**D2 – Ablauf einer Zusammenführung.** Unter einer Sperre (nur eine Zusammenführung gleichzeitig):

1. Korrespondenten frisch lesen; bleibender und wegfallende Einträge müssen existieren.
2. Protokolleintrag mit Status `laeuft` und den Einstellungen jedes wegfallenden Eintrags anlegen.
3. Je wegfallendem Eintrag: Dokument-IDs lesen und im Protokoll speichern, Sammeländerung, auf den
   Paperless-Auftrag warten, erneut zählen. Nur bei 0 löschen.
4. Rechnungsnamen nachziehen (D5), Namenscache leeren, Status `fertig` oder `teilweise`.

Die IDs werden **vor** dem Umhängen gespeichert. So kann Rückgängig auch nach einem Abbruch die
richtigen Dokumente zurückhängen. Verworfen: erst löschen, dann umhängen. Paperless setzt beim
Löschen den Korrespondenten der Dokumente auf leer, und die Zuordnung wäre verloren.

**Vorbedingung Superuser.** Löscht Lector den Quelleintrag, setzt Paperless den Korrespondenten aller
zugeordneten Dokumente auf leer (SET_NULL), auch solcher, die das Token nicht sehen darf. Deren IDs
liefert die Dokumentliste nicht, sie werden also nicht umgehängt. Deshalb prüft Lector vor dem ersten
Schreiben (in `merge` und `preview`), ob sein Paperless-Nutzer Superuser ist: `GET /api/ui_settings/`,
Feld `user.is_superuser` (`UiSettingsView` in `src/documents/views.py`, Paperless-ngx v3.6.2). Ist er
keiner, wirft `merge` `MergeError("rechte")` mit einer klaren Meldung, ohne Protokolleintrag und ohne
Schreibzugriff. Die Vorschau zeigt dieselbe Warnung, die Rückfrage bietet kein Ausführen an.

**D3 – Kandidaten per Namensvergleich (ohne externe Dienste).** Vereinheitlichen: Kleinschreibung,
Umlaute bleiben, Satzzeichen zu Leerzeichen, Rechtsformen aus einer festen Liste entfernen (GmbH,
mbH, AG, KG, OHG, UG, SE, GbR, e. V., Co., Ltd, Inc, haftungsbeschränkt). Zwei Einträge kommen in
eine Gruppe, wenn

- die vereinheitlichten Namen gleich sind, oder
- `difflib.SequenceMatcher` mindestens 0,88 ergibt, oder
- die Wörter des kürzeren Namens am Anfang des längeren stehen und mindestens ein Wort vier oder
  mehr Zeichen hat („Telekom“ ↔ „Telekom Deutschland“).

Gruppen bildet eine Union-Find-Struktur. Bei 282 Namen sind das rund 40 000 Vergleiche. Verworfen:
`rapidfuzz` als neue Abhängigkeit, weil die Standardbibliothek bei dieser Menge reicht.

**D4 – KI-Bewertung.** Neues Modul `app/correspondent_llm.py` mit eigenem Tool `report_groups`:
Gruppen aus IDs, Urteil (`gleich` | `verschieden` | `unsicher`), Konfidenz, Begründung,
`keep_id`. Ein Aufruf erhält alle Einträge als Zeilen `id | Name | Dokumente` und die Gruppen des
Namensvergleichs. Die KI bewertet diese Gruppen und darf weitere vorschlagen. Lector verwirft
unbekannte IDs, Gruppen mit weniger als zwei Einträgen und `keep_id` außerhalb der Gruppe. Den
HTTP-Teil mit Wiederholungen zieht Lector aus `recipient_llm.py` in eine gemeinsame Hilfsfunktion;
die Empfänger-Tests bleiben unverändert grün.

- **Konfiguration:** `FEATURE_CORRESPONDENT_LLM` und `CORRESPONDENT_LLM_MODEL` (Standard wie
  `RECIPIENT_LLM_MODEL`). Ohne Angabe ist der Schalter an, sobald `ANTHROPIC_API_KEY` gesetzt ist
  (Entscheidung des Nutzers, 2026-12-22); `false` schaltet ab. Ein ausdrückliches `true` ohne
  `ANTHROPIC_API_KEY` verhindert den Start, wie bei der Empfänger-KI.
- **Obergrenze:** Bei mehr als 2000 Einträgen schickt Lector nur die Gruppen des Namensvergleichs
  zur Bewertung, keine vollständige Liste.

Verworfen: Paare einzeln bewerten lassen. Das sind viele Aufrufe und finden keine Dubletten ohne
gemeinsamen Wortlaut.

**D5 – Lectors Daten nachziehen.** `Repository.rename_invoice_correspondents(paperless_ids, name)`
setzt `paperless_invoices.correspondent` für die umgehängten Dokumente. Zusätzlich bekommen
übrige Zeilen mit einem wegfallenden Namen den bleibenden Namen, für den Fall eines veralteten
Sync-Stands. Rückgängig setzt nur die zurückgehängten Dokumente auf den alten Namen.
`_name_cache` für `correspondent` wird geleert. Der nächste Rechnungs-Sync bestätigt den Stand.

**D6 – Suche synchron, Ergebnis gespeichert.** „Kandidaten suchen“ ist ein POST, der Namensvergleich
und KI-Aufruf ausführt (KI-Timeout 60 s) und das Ergebnis in `correspondent_candidate_runs`
(eine Zeile, `CHECK (id=1)`) speichert. Die Seite liest daraus. Dokumentzahlen und Existenz prüft
die Rückfrage frisch. Verworfen: Hintergrundauftrag mit Statusabfrage. Für einen Nutzer am Desktop
und eine Suche von wenigen Sekunden ist das zu viel Mechanik.

**D7 – Tabellen.**

- `correspondent_candidate_runs` (id=1, `created_at`, `groups_json`, `ai_status`, `ai_error`)
- `correspondent_merges` (`id`, `created_at`, `user`, `target_id`, `target_name`,
  `sources_json` mit den Einstellungen, `moved_json` mit `{quelle: [doc_ids]}`, `status`
  `laeuft|fertig|teilweise|rueckgaengig`, `error`, `undone_at`, `undo_result_json`)
- `correspondent_not_duplicates` (`key` als sortierte IDs, `names_json`, `created_at`, `user`)

Eine Gruppe ist ausgeblendet, wenn ihre ID-Menge in einer abgelehnten Menge enthalten ist. Kommt ein
neuer Eintrag hinzu, ist sie keine Teilmenge mehr und erscheint wieder.

**D8 – Rückgängig.** Je wegfallendem Eintrag aus dem Protokoll:

1. Mit gespeicherten Einstellungen neu anlegen (neue ID). Gibt es den Namen inzwischen, wird dieser
   Eintrag verwendet und das Ergebnis vermerkt es.
2. Von den damals umgehängten Dokumenten nur die zurückhängen, die heute noch beim bleibenden
   Eintrag liegen (`correspondent__id=<target>&id__in=…`).
3. Rechnungsnamen der zurückgehängten Dokumente zurücksetzen, Status `rueckgaengig`.

Rückgängig ist nur möglich, solange der bleibende Eintrag existiert.

**D9 – Web.** Routen in `app/main.py` unter `/archiv/korrespondenten`:

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/archiv/korrespondenten` | Seite |
| POST | `…/suchen` | Suche |
| GET | `…/zusammenfuehren` | Rückfrage |
| POST | `…/zusammenfuehren` | Ausführen, verlangt `bestaetigt=1` |
| POST | `…/ablehnen` | Gruppe ausblenden |
| POST | `…/ablehnungen/{key}/zuruecknehmen` | Ausblendung zurücknehmen |
| POST | `…/protokoll/{id}/rueckgaengig` | Rückgängig |

Template `correspondents_merge.html` im Stil des Archivs: Gruppen nach Urteil sortiert
(`gleich` → `unsicher` → ohne Urteil → `verschieden`), je Gruppe Kontrollkästchen und eine
Auswahl „bleibt“, vorbelegt mit dem KI-Vorschlag oder sonst dem Eintrag mit den meisten Dokumenten.
Darunter das Protokoll und die abgelehnten Gruppen. Einstieg ist ein Link im Kopf der Archivseite.
Die Rückfrage ist eine eigene Seite, weil sie frische Zahlen und Zuordnungsregeln zeigt. Ein
`window.confirm` reicht dafür nicht.

## Risks / Trade-offs

- [Gelöschte Korrespondenten fallen aus Paperless-Regeln, Workflows und gespeicherten Ansichten]
  → Hinweis in der Rückfrage. Zuordnungsregeln der wegfallenden Einträge nennt die Rückfrage
  ausdrücklich, und Rückgängig stellt sie wieder her. Workflows prüft Lector nicht, weil das Token
  sie nicht zwingend lesen darf.
- [Rückgängig erzeugt neue IDs] → Paperless-Links mit alten IDs laufen ins Leere. Die Dokumente
  stimmen wieder; Paperless-Regeln mit der alten ID muss man in Paperless neu setzen. Das steht im
  Ergebnis von Rückgängig.
- [KI schlägt falsche Dubletten vor] → Die KI ändert nie etwas. Jede Zusammenführung braucht
  Auswahl und Rückfrage und ist rückgängig zu machen.
- [Namen gehen an die Anthropic-API] → Nur mit Schlüssel und ohne `FEATURE_CORRESPONDENT_LLM=false`. Es werden ausschließlich Namen und
  Dokumentzahlen gesendet, keine Dokumentinhalte.
- [Synchrone Suche blockiert die Anfrage bis zu 60 s] → Ein Nutzer, seltene Aktion. Die Seite zeigt
  während des Absendens „Suche läuft“. Bei Zeitüberschreitung gilt dasselbe wie bei einem
  KI-Fehler: Ergebnis des Namensvergleichs.
- [Gleichzeitige Änderung in Paperless während des Zusammenführens] → Erneutes Zählen vor dem
  Löschen. Bleiben Dokumente übrig, wird nicht gelöscht, Status `teilweise`.

## Migration Plan

- Neue Tabellen entstehen beim Start (`CREATE TABLE IF NOT EXISTS`); keine Datenmigration.
- Ausrollen wie üblich: PR, Image, Komodo (Pull und Deploy für `lector`). Die KI-Bewertung ist mit
  dem vorhandenen `ANTHROPIC_API_KEY` sofort an.
- Vor dem ersten echten Zusammenführen prüfen, dass Lectors Paperless-Token Korrespondenten löschen
  darf.
- Rollback: älteres Image. Die Tabellen stören eine ältere Version nicht. Schon ausgeführte
  Zusammenführungen bleiben in Paperless bestehen und lassen sich ohne die neue Version nicht per
  Knopf zurücknehmen; das Protokoll in SQLite bleibt dafür erhalten.
