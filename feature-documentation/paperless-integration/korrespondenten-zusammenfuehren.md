# Korrespondenten zusammenführen

**Module:** `app/correspondent_merge.py` (Ablauf, Protokoll, Rückgängig, Merkliste), `app/correspondent_candidates.py` (Namensvergleich, Gruppen), `app/correspondent_llm.py` (KI-Bewertung), `app/paperless.py` (`list_correspondents_full`, `document_ids_for_correspondent`, `set_correspondent`, `document_ids_with_correspondent`, `create_correspondent_full`, `delete_correspondent`, `correspondent_snapshot`), `app/repository.py` (`rename_invoice_correspondents` sowie die Methoden für Protokoll und Merkliste), `app/db.py` (drei Tabellen), `app/config.py` (`FEATURE_CORRESPONDENT_LLM`, `CORRESPONDENT_LLM_MODEL`).

**Tests:** `tests/test_korrespondenten_kandidaten.py`, `tests/test_korrespondenten_zusammenfuehren.py`, `tests/test_correspondent_llm.py`, `tests/test_korrespondenten_web.py` (Routen, Rückfrage, Sortierung und Vorbelegung im HTML).

**Stand:** Dienst und Weboberfläche sind umgesetzt (Routen in `app/main.py`, Templates `correspondents_merge.html` und `correspondents_merge_confirm.html`), der Rollout steht aus (siehe [prd/PROGRESS.md](../../prd/PROGRESS.md)).

## Zweck

Im Paperless-Bestand liegen Dubletten, etwa „Telekom“ und „Telekom Deutschland GmbH“. Dokumente eines Absenders hängen dann unter mehreren Namen, Archivfilter und die Kontext-Historie der Rechnungen zerfallen. Lector findet solche Gruppen, zeigt sie an und führt die gewählten Einträge nach einer Rückfrage zusammen. Jede Zusammenführung ist protokolliert und lässt sich rückgängig machen.

Lector ändert nie von selbst etwas. Die KI bewertet nur; zusammengeführt wird erst nach Auswahl und Bestätigung durch den Nutzer.

Das Zusammenführen war in [metadaten-pflege.md](metadaten-pflege.md) noch ausgeschlossen. Die Grenze zu Paperless steht in [PRODUCT.md](../../PRODUCT.md).

## Freischaltung

Wie beim Archiv: `PAPERLESS_URL` und `PAPERLESS_TOKEN` müssen gesetzt sein. Ohne Paperless-Anbindung darf die Seite nicht erreichbar sein und antwortet wie die übrigen Archivseiten mit 404. Die Anmeldung verlangt die globale Middleware wie bei allen Seiten. Einstieg ist der Link „Korrespondenten zusammenführen“ im Kopf der Archivseite.

## Ablauf

### 1. Kandidaten suchen

- Lector liest alle Korrespondenten frisch aus Paperless, mit Dokumentzahl und Zuordnungseinstellungen.
- Der Namensvergleich (lokal, siehe unten) bildet Gruppen aus mindestens zwei Einträgen.
- Ist die KI-Bewertung eingeschaltet, sendet Lector die Einträge an die Anthropic-API (siehe [Konfiguration](#konfiguration)). Die KI bewertet die Gruppen und darf weitere vorschlagen.
- Das Ergebnis speichert Lector als **eine** letzte Suche (Tabelle `correspondent_candidate_runs`). Eine neue Suche ersetzt sie. Schlägt die KI fehl, bleibt das Ergebnis des Namensvergleichs, und der Fehler wird mit dem Ergebnis gespeichert (`ai_status`, `ai_error`).
- Gruppen, die als „kein Duplikat“ markiert sind, erscheinen in der angezeigten Suche nicht (siehe 5.).
- Die Gruppen werden nach Urteil und danach nach Dokumentzahl sortiert (`sort_groups`).

### 2. Rückfrage

Vor dem Zusammenführen liest Lector die betroffenen Einträge erneut (`CorrespondentMergeService.preview`). Dabei ändert sich nichts. Die Rückfrage zeigt:

- den bleibenden Eintrag mit Name und Dokumentzahl,
- die wegfallenden Einträge mit Name, Dokumentzahl und ihrer automatischen Zuordnung. Ohne Zuordnung steht dort „keine automatische Zuordnung“, sonst der Algorithmus und das Suchmuster (`rule_text`),
- die Zahl der umzuhängenden Dokumente (`documents_to_move`) und die Dokumentzahl des bleibenden Eintrags danach (`target_total_after`),
- den Hinweis, dass wegfallende Einträge in Paperless gelöscht werden und ihre Zuordnungsregeln entfallen.

Ohne Bestätigung ändert Lector nichts.

### 3. Zusammenführen

Ablauf in `CorrespondentMergeService.merge`:

1. **Sperre:** Pro Prozess läuft nur eine Zusammenführung oder Rückgängig-Aktion. Ein paralleler Aufruf wird mit „Es läuft bereits eine Zusammenführung.“ abgewiesen.
2. **Prüfen:** Der bleibende Eintrag darf nicht zugleich wegfallen. Alle beteiligten Einträge müssen in Paperless noch existieren. Sonst bricht Lector ab, bevor ein Protokoll entsteht, und verlangt eine neue Suche.
3. **Protokoll anlegen** mit Status `laeuft`. Gespeichert werden die Einstellungen jedes wegfallenden Eintrags: Name, `match`, `matching_algorithm`, `is_insensitive`, Eigentümer und Berechtigungen.
4. **Je wegfallendem Eintrag:**
   - Lector liest die Dokument-IDs und speichert sie **vor** dem Umhängen im Protokoll. So findet Rückgängig die Dokumente auch nach einem Abbruch.
   - Sammeländerung auf den bleibenden Eintrag (Paperless-Methode `set_correspondent`, Blöcke zu 500 Dokumenten). Paperless führt die Änderung asynchron aus. Lector wartet je Block bis zu 60 Sekunden auf den Auftrag und wertet dessen Ergebnis aus.
   - Lector zählt die Dokumente des wegfallenden Eintrags erneut. Nur wenn keines mehr zugeordnet ist, löscht Lector den Eintrag in Paperless. Bleibt eines übrig, bleibt der Eintrag stehen.
5. **Lectors Rechnungsdaten nachziehen:** Für die Dokumente der tatsächlich gelöschten Einträge setzt Lector den Korrespondenten in `paperless_invoices` auf den bleibenden Namen. Der Namens-Cache wird geleert, damit die Auswahl im Bearbeiten-Modus den weggefallenen Namen nicht mehr anbietet.
6. **Status setzen:** `fertig`, oder `teilweise`, wenn ein Schritt fehlschlug. Der Fehlertext steht im Protokoll (`error`).

Scheitert ein Schritt nach dem Anlegen des Protokolls, bleibt der Eintrag mit Status `teilweise` stehen. Was bis dahin umgehängt wurde, steht im Protokoll (`moved_json`) und lässt sich zurückhängen.

### 4. Rückgängig

`CorrespondentMergeService.undo` arbeitet ein Protokoll ab. Möglich ist es, solange der Status `fertig` oder `teilweise` ist und der bleibende Eintrag in Paperless existiert. Das Protokoll zeigt das vorab (`undo_possible`). Kann Paperless nicht gelesen werden, gilt Rückgängig als nicht möglich.

1. Lector setzt den Status auf `laeuft`. Schlägt der Lauf fehl, bekommt das Protokoll seinen vorherigen Status zurück.
2. Je wegfallendem Eintrag:
   - Gibt es den Namen in Paperless schon (Groß- und Kleinschreibung egal), verwendet Lector diesen Eintrag. Er behält seine Einstellungen, das Ergebnis vermerkt es.
   - Sonst legt Lector den Eintrag mit den gespeicherten Einstellungen neu an. Paperless vergibt dabei eine **neue ID**. Das Ergebnis weist darauf hin, dass Regeln, Workflows und Ansichten mit der alten ID in Paperless neu gesetzt werden müssen.
   - Von den damals umgehängten Dokumenten hängt Lector nur die zurück, die noch beim bleibenden Eintrag liegen. Die übrigen nennt das Ergebnis; sie bleiben unverändert.
   - Die Rechnungsdaten der zurückgehängten Dokumente bekommen wieder den alten Namen.
3. Status `rueckgaengig`, Zeitpunkt (`undone_at`), Ergebnis (`undo_result_json`) und Nutzer werden gespeichert.

Ein zweites Rückgängig auf dasselbe Protokoll wird mit „schon rückgängig gemacht oder läuft noch“ abgewiesen.

### 5. Kein Duplikat

- Eine Gruppe lässt sich als „kein Duplikat“ markieren (`reject`). Lector speichert sie in `correspondent_not_duplicates`, der Schlüssel ist die aufsteigend sortierte ID-Liste, kommagetrennt.
- Eine Gruppe wird bei der Suche ausgeblendet, wenn alle ihre IDs in einer abgelehnten Menge stehen. Kommt ein weiterer Eintrag hinzu, ist sie keine Teilmenge mehr und erscheint wieder.
- Die Markierung lässt sich zurücknehmen (`unreject`).

## Namensvergleich

Grundlage ist `normalize_name` in `app/correspondent_candidates.py`:

- Kleinschreibung, Satzzeichen werden zu Leerzeichen. Umlaute bleiben.
- Rechtsformen fallen weg, als einzelne Wörter: `gmbh`, `mbh`, `ag`, `kg`, `ohg`, `ug`, `se`, `gbr`, `co`, `ltd`, `inc`, `ek`, `haftungsbeschränkt`, `kgaa`. Besteht ein Name nur aus einer Rechtsform, bleibt sie erhalten.

Zwei Einträge gehören in eine Gruppe, wenn eine der Regeln greift:

- Die vereinheitlichten Namen sind gleich.
- Die Ähnlichkeit (`difflib.SequenceMatcher`) ist mindestens 0,88. Namen unter 5 Zeichen werden dafür nicht verglichen.
- Die Wörter des kürzeren Namens stehen am Anfang des längeren (Präfix-Regel, z. B. „Telekom“ und „Telekom Deutschland“). Dafür muss ein Wort mindestens 4 Zeichen haben. Allgemeine Wörter wie „Stadtwerke“, „Bank“ oder „Versicherung“ allein genügen nicht.

Gruppen entstehen per Union-Find: Passt A zu B und B zu C, bilden alle drei eine Gruppe.

## KI-Bewertung

Modul `app/correspondent_llm.py`, Klasse `CorrespondentRater`.

- **Schalter:** `FEATURE_CORRESPONDENT_LLM` ist ohne Angabe an, sobald `ANTHROPIC_API_KEY` gesetzt ist. `false` schaltet ab. `true` ohne Schlüssel bricht den Start ab (Prüfung in `app/config.py`). Das Modell steht in `CORRESPONDENT_LLM_MODEL`.
- **Gesendet wird:** je Eintrag die ID, der Name und die Dokumentzahl als Zeile (`id | Name | Dokumente`), dazu die Gruppen des Namensvergleichs. Keine Dokumentinhalte.
- **Obergrenze:** Bei mehr als 2000 Einträgen geht nur die Liste der Einträge aus den Namensgruppen an die API.
- **Antwort:** Die KI meldet ihr Urteil über das Tool `report_groups`. Je Gruppe stehen IDs, Urteil (`gleich`, `verschieden`, `unsicher`), Konfidenz zwischen 0 und 1, eine Begründung und `keep_id` (der Eintrag, dessen Name bleiben soll). Zusätzlich darf die KI weitere Gruppen vorschlagen.
- **Prüfung der Antwort:** Unbekannte IDs werden verworfen, Gruppen mit weniger als zwei Einträgen fallen weg, und eine `keep_id` außerhalb der Gruppe wird verworfen.
- **Fehler:** Zeitüberschreitung nach 60 Sekunden, ein Fehlerstatus der API oder eine Antwort ohne Tool-Aufruf ergeben einen `CorrespondentRaterError`. Die Suche zeigt dann den Namensvergleich und den Fehler. Überlastete Antworten (529) werden wiederholt.
- Die KI ändert nie Daten. Ihre Vorschläge sind nur Kandidaten, die der Nutzer bestätigen muss.

## Konfiguration

| Variable | Standard | Wirkung |
|---|---|---|
| `FEATURE_CORRESPONDENT_LLM` | ohne Angabe | Ohne Angabe an, sobald `ANTHROPIC_API_KEY` gesetzt ist. `false` schaltet ab. `true` ohne Schlüssel ist ein Startfehler. |
| `CORRESPONDENT_LLM_MODEL` | wie `RECIPIENT_LLM_MODEL` (Standard `claude-sonnet-4-6`) | Modell der Bewertung |

Vollständige Liste: [konfiguration.md](../konfiguration.md).

Ohne Schlüssel oder mit `FEATURE_CORRESPONDENT_LLM=false` läuft nur der Namensvergleich. Dann geht nichts an einen externen Dienst.

## Datenhaltung

Drei Tabellen in `app/db.py`, angelegt über `CREATE TABLE IF NOT EXISTS`. Es gibt keine Datenmigration.

- `correspondent_candidate_runs`: genau eine Zeile (`id = 1`). Enthält die letzte Suche (`groups_json`), den KI-Status (`ai_status`) und den KI-Fehler (`ai_error`).
- `correspondent_merges`: das Protokoll. Spalten: `created_at`, `user`, `target_id`, `target_name`, `sources_json` (Einstellungen der wegfallenden Einträge), `moved_json` (`{Quell-ID: [Dokument-IDs]}`), `status` (`laeuft`, `fertig`, `teilweise`, `rueckgaengig`), `error`, `undone_at`, `undo_result_json`.
- `correspondent_not_duplicates`: abgelehnte Gruppen (`key`, `names_json`, `created_at`, `user`).

Lectors Rechnungen speichern den Korrespondenten nur als **Namen** in `paperless_invoices.correspondent`. Es gibt keinen Fremdschlüssel auf Korrespondenten. Deshalb zieht `rename_invoice_correspondents` die Namen nach.

## Paperless-Rechte

Lectors `PAPERLESS_TOKEN` braucht in Paperless:

- Lesen der Korrespondenten mit Berechtigungen (`GET /api/correspondents/?full_perms=true`),
- Ändern von Dokumenten per Sammeländerung (`POST /api/documents/bulk_edit/` mit `method: set_correspondent`),
- Anlegen von Korrespondenten für Rückgängig (`POST /api/correspondents/`),
- Löschen von Korrespondenten (`DELETE /api/correspondents/{id}/`).

**Vorbedingung Superuser:** Das Zusammenführen braucht einen Paperless-Superuser. Löscht Lector den Quelleintrag, verlieren Dokumente, die das Token nicht sehen darf, ihren Korrespondenten (Paperless setzt ihn beim Löschen auf leer); sie lassen sich nicht umhängen, weil Lector ihre IDs nicht kennt. Lector prüft das vor dem ersten Schreiben über `GET /api/ui_settings/` (Feld `user.is_superuser`, Paperless-ngx 3.6.2). Ist das Konto kein Superuser, bricht das Zusammenführen mit einer klaren Meldung ab, ohne etwas zu ändern. Die Rückfrage zeigt dieselbe Warnung und bietet kein Ausführen an.

Die Sammeländerung ist in Paperless-ngx 3.6.2 asynchron (Befund im Quelltext, siehe `openspec/changes/korrespondenten-zusammenfuehren/design.md`, D1). Lector wartet deshalb auf den Auftrag. Vor dem ersten echten Zusammenführen ist zu prüfen, dass der Token Korrespondenten löschen darf.

## Fehlerbilder

| Fehler | Ursache | Verhalten |
|---|---|---|
| Fehlende Rechte (403) | Der Token darf Korrespondenten nicht löschen oder Dokumente nicht ändern. Meldung: „In Paperless fehlt die Berechtigung (403).“ | Der Lauf stoppt an dieser Stelle. Bereits umgehängte Dokumente stehen im Protokoll, Status `teilweise`. Rückgängig hängt sie zurück. |
| Paperless-Fehler | Sammeländerung scheitert, der Auftrag läuft länger als 60 Sekunden, oder Paperless ist nicht erreichbar | Status `teilweise`. Ein Eintrag mit verbliebenen Dokumenten wird nicht gelöscht. |
| Restdokumente nach dem Umhängen | Während des Laufs kamen Dokumente hinzu oder das Umhängen war unvollständig | Der Eintrag bleibt stehen, die Meldung nennt die Anzahl, Status `teilweise`. |
| Teilergebnis | Fehler nach dem ersten wegfallenden Eintrag | Erledigte Einträge bleiben gelöscht, ihre Rechnungen tragen den neuen Namen. Status `teilweise`. |
| Eintrag fehlt | Ein beteiligter Eintrag ist in Paperless inzwischen weg | Kein Protokoll, Abbruch mit dem Hinweis, die Suche neu zu starten. |
| Konflikt | Zweiter Lauf im selben Prozess, Ziel und Quelle sind identisch, oder das Protokoll ist schon rückgängig gemacht | Keine Änderung. |
| Rückgängig schlägt fehl | Paperless-Fehler während des Rückgängig-Laufs | Der vorherige Status (`fertig` oder `teilweise`) wird wiederhergestellt. |

## Routen

Alle Routen antworten ohne Archiv mit 404. Nach einer Aktion leiten sie mit fester Ergebnismeldung zurück auf die Seite (`?ergebnis=…`). Ein Fehler des Dienstes zeigt die Seite direkt mit Meldung: fehlende Rechte 403, Paperless-Fehler 502, fehlender Eintrag und Konflikt 409.

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/archiv/korrespondenten` | Seite mit der letzten Suche, Protokoll und Merkliste |
| POST | `/archiv/korrespondenten/suchen` | Suche starten |
| GET | `/archiv/korrespondenten/zusammenfuehren` | Rückfrage |
| POST | `/archiv/korrespondenten/zusammenfuehren` | Zusammenführen, verlangt `bestaetigt=1` |
| POST | `/archiv/korrespondenten/ablehnen` | Gruppe als „kein Duplikat“ markieren |
| POST | `/archiv/korrespondenten/ablehnungen/{key}/zuruecknehmen` | Markierung zurücknehmen |
| POST | `/archiv/korrespondenten/protokoll/{id}/rueckgaengig` | Rückgängig |

## Grenzen

- **Regeln, Workflows, Mail-Regeln und gespeicherte Ansichten** in Paperless prüft Lector nicht. Sie verlieren den Bezug, wenn der wegfallende Eintrag gelöscht wird. Die Rückfrage nennt die Zuordnung des Eintrags. Workflows liest Lector nicht, weil das Token sie nicht zwingend lesen darf (Design, Risiken).
- **Neue IDs nach Rückgängig:** Paperless-Links oder Regeln mit der alten ID laufen ins Leere und müssen in Paperless neu gesetzt werden. Die Dokumente stimmen wieder.
- **Nur Korrespondenten.** Tags und Dokumenttypen führt Lector nicht zusammen. Umbenennen und Löschen von Stammdaten bleiben in Paperless ([metadaten-pflege.md](metadaten-pflege.md)).
- **Sperre pro Prozess.** Die Sperre gilt nur innerhalb eines Lector-Prozesses.
- **Keine laufende Übernahme aus Paperless.** Was sich in Paperless ändert, erscheint erst bei der nächsten Suche oder Rückfrage.
- **Keine Schnittstelle und keine App.** Die JSON-Schnittstelle unter `/api/v1` und die iOS-App kennen das Zusammenführen noch nicht (Design, Nicht-Ziele).
- Die Suche läuft synchron. Mit KI kann sie bis zu 60 Sekunden dauern (Design D6).

## Bedienung

- Die Seite liest Namen und Dokumentzahlen bei jedem Aufruf frisch aus Paperless. Der gespeicherte Suchlauf enthält nur die IDs der Gruppen.
- Je Eintrag gibt es ein Kontrollkästchen „mit zusammenführen“ und eine Auswahl „bleibt“. Bei Urteil „gleich“ sind alle Einträge vorausgewählt, sonst keiner. „Bleibt“ ist mit dem KI-Vorschlag vorbelegt, sonst mit dem Eintrag mit den meisten Dokumenten.
- Ein Protokolleintrag, der nach einem Neustart auf `laeuft` hängt, gilt als `teilweise` und lässt sich rückgängig machen.
