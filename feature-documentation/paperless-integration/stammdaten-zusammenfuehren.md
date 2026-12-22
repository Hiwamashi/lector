# Stammdaten zusammenführen

**Module:**

- `app/masterdata_merge.py` (`MasterdataMergeService`: Vorschau, Zusammenführen, Rückgängig, Suche, Merkliste, letzte Suche je Art)
- `app/masterdata_kinds.py` (`MasterKind`: Beschreibung je Art, `KINDS`, `get_kind`)
- `app/masterdata_candidates.py` (Namensvergleich, Gruppen, `combine`, `sort_groups`)
- `app/masterdata_llm.py` (KI-Bewertung `MasterdataRater`, Prompt und Werkzeug je Art, `MAX_ENTRIES`)
- `app/paperless.py` (Lesen je Art über `list_full`, Dokument-IDs, Sammeländerungen `set_correspondent`, `set_document_type`, `modify_tags`, Anlegen `create_full`, Löschen `delete_entry`, `is_superuser`)
- `app/repository.py` (Protokoll, Merkliste, letzte Suche je Art)
- `app/db.py` (Tabellen, `_MIGRATIONS`, Übernahme des bisherigen Suchlaufs)
- `app/config.py` (Namen der geschützten Einträge, `FEATURE_CORRESPONDENT_LLM`, `CORRESPONDENT_LLM_MODEL`)
- Weiterleitungen unter den alten Namen, damit bestehende Importe laufen: `app/correspondent_merge.py`, `app/correspondent_candidates.py`, `app/correspondent_llm.py`
- Routen: `app/main.py` (Block „Stammdaten zusammenführen“), Templates `masterdata_merge.html` und `masterdata_merge_confirm.html`

**Tests:** `tests/test_stammdaten_zusammenfuehren.py`, `tests/test_stammdaten_kandidaten.py`, `tests/test_korrespondenten_zusammenfuehren.py`, `tests/test_korrespondenten_kandidaten.py`, `tests/test_correspondent_llm.py`, `tests/test_korrespondenten_web.py`, `tests/test_stammdaten_web.py`.

**Stand:** Dienst, Paperless-Zugriff, Datenhaltung, Kandidaten und KI sind je Art umgesetzt (Gruppen 1 bis 3 des Changes). Die Weboberfläche nach D8 ist in Arbeit, der Rollout steht aus (siehe [prd/PROGRESS.md](../../prd/PROGRESS.md)). Change: `openspec/changes/stammdaten-zusammenfuehren/`.

Die Funktion löst die frühere Seite „Korrespondenten zusammenführen“ ab, deren Ablauf sie übernimmt. Die alte Beschreibung steht nur noch als Verweis in [korrespondenten-zusammenfuehren.md](korrespondenten-zusammenfuehren.md).

## Zweck

Im Paperless-Bestand liegen Dubletten nicht nur bei Korrespondenten. Bei Tags und Dokumenttypen gibt es Schreibvarianten desselben Begriffs, und KI-Werkzeuge haben Begründungstext in Tag-Namen geschrieben (etwa `rewe\n\nWait`). Im Alltag nutzt man nur Lector, deshalb soll sich die Bereinigung dort mit demselben Ablauf erledigen lassen.

Lector ändert nie von selbst etwas. Die KI bewertet nur; zusammengeführt wird erst nach Auswahl und Bestätigung durch den Nutzer.

## Die drei Arten

| Art | Schlüssel | Bereich (URL) | Paperless-Pfad | Besonderheiten |
|---|---|---|---|---|
| Korrespondenten | `correspondent` | `korrespondenten` | `correspondents` | Rechtsformen beim Namensvergleich entfernt; Lectors Rechnungsdaten tragen den Namen und werden nachgezogen |
| Dokumenttypen | `document_type` | `dokumenttypen` | `document_types` | Ohne Rechtsformen im Namensvergleich; geschützt ist der Rechnungs-Dokumenttyp |
| Tags | `tag` | `tags` | `tags` | Unter-Tags, Posteingangs-Tags und Ober-Tags haben eigene Regeln (siehe unten) |

Alle drei Arten teilen sich Dienst, Protokoll, Merkliste und Sperre. Die Art wird je Aufruf mitgegeben (`MasterKind` in `app/masterdata_kinds.py`). Der Vorgabewert des Dienstes ist Korrespondent, damit bestehende Aufrufe unverändert laufen.

## Freischaltung

- Wie bei den übrigen Archivseiten braucht die Seite `PAPERLESS_URL` und `PAPERLESS_TOKEN`. Ohne Paperless-Anbindung ist sie nicht erreichbar.
- Die Anmeldung verlangt die globale Middleware wie bei allen Seiten.
- Vorbedingung ist ein Paperless-Superuser. Lector prüft das vor dem ersten Schreiben über `is_superuser` in `app/paperless.py`. Ist das Konto kein Superuser, bricht das Zusammenführen mit einer klaren Meldung ab, ohne etwas zu ändern. Begründung: Löscht Lector den wegfallenden Eintrag, verlieren Dokumente, die das Token nicht sehen darf, ihre Zuordnung; sie lassen sich nicht umhängen, weil Lector ihre IDs nicht kennt.
- Der Einstieg ist der Link „Stammdaten zusammenführen“ im Kopf der Archivseite. Die Seite hat die Reiter Korrespondenten, Dokumenttypen und Tags.

## Ablauf

Der Ablauf ist für alle drei Arten gleich.

### 1. Kandidaten suchen

- Lector liest alle Einträge der Art frisch aus Paperless, mit Dokumentzahl und Einstellungen (`GET /api/{pfad}/?full_perms=true`, Seitengröße 500).
- Der Namensvergleich bildet Gruppen aus mindestens zwei Einträgen (lokal, siehe unten).
- Ist die KI-Bewertung eingeschaltet, bewertet sie die Gruppen und darf weitere vorschlagen. Die Abfrage läuft mit einer Obergrenze von 60 Sekunden.
- Das Ergebnis speichert Lector als **eine** letzte Suche je Art (Tabelle `masterdata_candidate_runs`, Schlüssel `kind`). Eine neue Suche ersetzt die der Art. Der KI-Status ist `ok`, `aus` (nicht eingerichtet) oder `fehler`; bei `fehler` bleibt das Ergebnis des Namensvergleichs, und der Grund wird gespeichert.
- Gruppen, die als „kein Duplikat“ markiert sind, erscheinen nicht (siehe 5.).
- Die Gruppen werden nach Urteil und danach nach Dokumentsumme sortiert (`sort_groups`).

### 2. Rückfrage

Vor dem Zusammenführen liest Lector die beteiligten Einträge erneut (`MasterdataMergeService.preview`). Dabei ändert sich nichts. Die Rückfrage zeigt:

- den bleibenden Eintrag mit Name und Dokumentzahl,
- die wegfallenden Einträge mit Name, Dokumentzahl und ihrer automatischen Zuordnung (`rule_text`; ohne Zuordnung steht dort „keine automatische Zuordnung“),
- die Zahl der umzuhängenden Dokumente und die Dokumentzahl des bleibenden Eintrags danach,
- bei Tags die Ober-Tags des bleibenden Tags (siehe Tag-Regeln),
- ob Lectors Paperless-Konto Superuser ist. Ist es das nicht, bietet die Rückfrage kein Ausführen an.

Ohne Bestätigung ändert Lector nichts.

### 3. Zusammenführen

Ablauf in `MasterdataMergeService.merge`:

1. **Sperre:** Pro Prozess läuft nur eine Zusammenführung oder Rückgängig-Aktion. Ein paralleler Aufruf wird mit „Es läuft bereits eine Zusammenführung.“ abgewiesen.
2. **Prüfen:** Der bleibende Eintrag darf nicht zugleich wegfallen. Alle beteiligten Einträge müssen in Paperless noch existieren; sonst bricht Lector ab, bevor ein Protokoll entsteht.
3. **Auswahl prüfen** (vor jedem Schreiben): geschützte Einträge als Quelle und die Tag-Regeln (unten). Eine Ablehnung ergibt einen Fehler der Art `konflikt` oder `geschuetzt` mit Begründung.
4. **Superuser-Prüfung** (siehe Freischaltung).
5. **Protokoll anlegen** mit Status `laeuft`. Gespeichert werden die Einstellungen jedes wegfallenden Eintrags: Name, `match`, `matching_algorithm`, `is_insensitive`, Eigentümer und Berechtigungen. Bei Tags kommen Farbe, Posteingangs-Kennzeichen und Ober-Tag dazu.
6. **Je wegfallendem Eintrag:**
   - Lector liest die Dokument-IDs und speichert sie **vor** dem Umhängen im Protokoll (`moved_json`). So findet Rückgängig die Dokumente auch nach einem Abbruch.
   - Bei Tags speichert Lector zusätzlich, welche dieser Dokumente den bleibenden Tag schon trugen (`had_target`, siehe Tag-Regeln).
   - Sammeländerung auf den bleibenden Eintrag: `set_correspondent`, `set_document_type` bzw. bei Tags `modify_tags` mit `add_tags=[Ziel]` und `remove_tags=[Quelle]`. Paperless führt sie asynchron aus; Lector wartet auf den Auftrag.
   - Lector zählt die Dokumente des wegfallenden Eintrags erneut. Nur wenn keines mehr zugeordnet ist, löscht Lector den Eintrag (`DELETE /api/{pfad}/{id}/`). Bleibt eines übrig, bricht der Lauf mit einer Meldung ab und der Eintrag bleibt stehen.
7. **Nachziehen:** Nur bei Korrespondenten setzt Lector für die Dokumente gelöschter Einträge den Namen in `paperless_invoices` auf den bleibenden Namen (`rename_invoice_correspondents`). Bei Dokumenttypen und Tags gibt es dort nichts nachzuziehen. Der Namens-Cache der Art wird geleert.
8. **Status setzen:** `fertig`, oder `teilweise`, wenn ein Schritt fehlschlug. Der Fehlertext steht im Protokoll (`error`).

Scheitert ein Schritt nach dem Anlegen des Protokolls, bleibt der Eintrag mit Status `teilweise` stehen. Was bis dahin umgehängt wurde, steht im Protokoll und lässt sich zurückhängen.

## Geschützte Einträge

Lector verwendet einige Einträge selbst. Sie dürfen nicht wegfallen, können aber der bleibende Eintrag sein (Design D5).

| Art | Konfigurationsvariable | Standardwert | Verwendung |
|---|---|---|---|
| Dokumenttyp | `PAPERLESS_INVOICE_DOCTYPE` | `Rechnung` | Dokumenttyp für Rechnungen |
| Tag | `SEVDESK_TAG` | `sevdesk` | Tag für den SevDesk-Export |
| Tag | `TAG_SEVDESK_DONE` | `sevdesk-exportiert` | Tag für exportierte Rechnungen |
| Tag | `TAG_PAID` | `überwiesen` | Tag für überwiesene Rechnungen |

- Maßgeblich ist der konfigurierte Name; die Standardwerte gelten nur ohne Angabe. Der Vergleich ignoriert Groß- und Kleinschreibung und Leerzeichen am Rand.
- Als wegfallender Eintrag ist ein geschützter Name abgelehnt (Fehlerart `geschuetzt`), in Vorschau und Ausführung, mit dem Verwendungszweck als Grund.
- Als bleibender Eintrag ist er erlaubt. Die Seite kennzeichnet ihn mit „von Lector verwendet“, belegt ihn als bleibenden Eintrag vor und wählt ihn nie als wegfallenden Eintrag vor.
- Ohne Konfiguration (ohne Einstellungen im Dienst) gibt es keine geschützten Einträge.

## Tag-Regeln

Tags bilden in Paperless eine Hierarchie. Diese Regeln stehen in `MasterdataMergeService._check_tags` und `_tag_children` (Befund zum Quelltext von Paperless-ngx 3.6.2, siehe [Design](../../openspec/changes/stammdaten-zusammenfuehren/design.md)).

### Unter-Tags

- Ein wegfallendes Tag mit Unter-Tags wird abgelehnt. Paperless löscht beim Löschen eines Tags die Unter-Tags mit. Die Meldung nennt die Unter-Tags und schlägt vor, sie zuerst umzuhängen oder zusammenzuführen.
- Unter-Tags erkennt Lector daran, dass ein anderes Tag das Tag als Ober-Tag (`parent`) hat, oder an der Liste `children`.
- Ein Ziel mit Unter-Tags ist erlaubt. Das betrifft das Rückgängig (siehe unten).

### Posteingang

- Ein Posteingangs-Tag (`is_inbox_tag`) darf nur in ein anderes Posteingangs-Tag aufgehen. Sonst bekämen neue Dokumente kein Posteingangs-Tag mehr; die Meldung lehnt das ab.
- Ein normales Tag als Ziel eines Posteingangs-Tags ist damit abgelehnt. Umgekehrt ist ein Posteingangs-Tag als Ziel für ein normales Tag möglich.

### Ober-Tags des Ziels

- Hat der bleibende Tag Ober-Tags (die ganze Kette nach oben), nennt die Rückfrage sie. Paperless hängt sie den umgehängten Dokumenten mit an, auch wenn sie dort vorher fehlten.

### Dokumente mit beiden Tags

- Trägt ein Dokument den wegfallenden und den bleibenden Tag, behält es den bleibenden Tag genau einmal (Spec `Tag-Hierarchie beim Zusammenführen`).
- Dafür merkt sich Lector vor dem Umhängen (`had_target`), welche Dokumente den bleibenden Tag schon trugen. Das braucht das Rückgängig.

## Rückgängig

Rückgängig ist für alle drei Arten möglich (`undo_supported` ist bei allen gesetzt). Voraussetzungen:

- Der Status ist `fertig` oder `teilweise`.
- Der bleibende Eintrag existiert in Paperless noch. Das Protokoll zeigt das vorab (`undo_possible`). Kann Paperless nicht gelesen werden, gilt Rückgängig als nicht möglich.
- Ein Protokoll lässt sich nur einmal rückgängig machen.
- Ein Protokoll mit Status `laeuft` (nach Neustart) gilt als `teilweise`.

Die Art steht im Protokoll. Ein Protokolleintrag lässt sich nur unter seiner eigenen Art rückgängig machen; eine falsche Art ergibt 404.

### Gemeinsame Regeln

1. Gibt es den Namen in Paperless genau einmal (ohne Groß- und Kleinschreibung, und nie der bleibende Eintrag), verwendet Lector diesen Eintrag. Er behält seine Einstellungen.
2. Sonst legt Lector den Eintrag mit den gespeicherten Einstellungen neu an. Paperless vergibt dabei eine **neue ID**. Das Ergebnis weist darauf hin, dass Regeln, Workflows und Ansichten mit der alten ID in Paperless neu gesetzt werden müssen.
3. Gibt es den Namen mehrfach oder lässt er sich nicht neu anlegen, weil er schon belegt ist, bricht Rückgängig mit der Meldung ab, den gleichnamigen Eintrag in Paperless umzubenennen.

### Korrespondenten und Dokumenttypen

- Lector hängt die Dokumente, die noch beim bleibenden Eintrag liegen, an den wiederhergestellten Eintrag zurück (Sammeländerung). Dokumente, die inzwischen anders zugeordnet sind, bleiben unverändert und werden genannt.
- Bei Korrespondenten bekommen die Rechnungsdaten in Lector wieder den alten Namen.

### Tags (Design D4)

1. Das Tag wird mit den gespeicherten Einstellungen neu angelegt: Name, Farbe, Posteingangs-Kennzeichen und Zuordnung. Das Ober-Tag setzt Lector nur, wenn es noch existiert. Sonst legt Lector das Tag auf oberster Ebene an und vermerkt das im Ergebnis.
2. Lector hängt das wiederhergestellte Tag allen noch vorhandenen protokollierten Dokumenten an. Fehlende Dokumente nennt das Ergebnis.
3. Den bleibenden Tag nimmt Lector nur bei Dokumenten ab, die ihn vor dem Zusammenführen **nicht** trugen (`had_target`) und die ihn noch tragen. Dokumente, die ihn vorher schon hatten, behalten ihn.
4. Hat der bleibende Tag inzwischen Unter-Tags (oder wird der wiederhergestellte Tag darunter angelegt), nimmt Lector den bleibenden Tag nicht ab. Sonst würde Paperless die Unter-Tags von diesen Dokumenten mit entfernen. Das Ergebnis nennt die übersprungenen Dokumente.
5. Ober-Tags, die Paperless beim Zusammenführen mit angehängt hat, bleiben an den Dokumenten. Lector nimmt sie nicht ab; das Ergebnis nennt das.

### Ergebnis

Das Ergebnis je Lauf enthält: die wiederhergestellten Einträge (Name, neue ID, ob neu angelegt, Zahl der zurückgehängten Dokumente), die Gesamtzahl, die übersprungenen Dokumente, bei Tags die Dokumente ohne Abnehmen (`not_removed`) und Hinweise (Notizen).

## Kein Duplikat

- Eine Gruppe lässt sich als „kein Duplikat“ markieren (`reject`). Die Markierung gilt je Art.
- Eine Gruppe wird ausgeblendet, wenn alle ihre IDs in einer abgelehnten Menge stehen. Kommt ein weiterer Eintrag hinzu, erscheint sie wieder.
- Die Markierung lässt sich zurücknehmen (`unreject`).

## Namensvergleich

Grundlage sind `normalize_name` und `find_groups` in `app/masterdata_candidates.py`. Der Vergleich ist lokal, ohne externe Dienste.

- Kleinschreibung; Satzzeichen, Zeilenumbrüche und Tabs werden zu Leerzeichen. Umlaute bleiben.
- **Rechtsformen** (`gmbh`, `ag`, `kg`, `ohg`, `ug`, `se`, `gbr`, `co`, `ltd`, `inc`, `ek`, `haftungsbeschränkt`, `kgaa` und weitere) entfernt der Vergleich **nur bei Korrespondenten**. Bei Dokumenttypen und Tags sind es normale Wörter.
- Zwei Einträge gehören in eine Gruppe, wenn eine der Regeln greift:
  - Die vereinheitlichten Namen sind gleich.
  - Die Ähnlichkeit (`difflib.SequenceMatcher`) ist mindestens 0,88. Namen unter 5 Zeichen werden dafür nicht verglichen.
  - Die Wörter des kürzeren Namens stehen am Anfang des längeren (Präfix-Regel). Dafür muss ein Wort mindestens 4 Zeichen haben. Allgemeine Wörter (etwa `stadt`, `bank`, `der`, `die`, `das`, `service`) allein genügen nicht.
- Die Präfix-Regel erfasst also `rewe` und `rewe\n\nWait`: Nach der Normalisierung ist es `rewe` und `rewe wait`.
- Gruppen entstehen per Union-Find: Passt A zu B und B zu C, bilden alle drei eine Gruppe.

## KI-Bewertung je Art

Modul `app/masterdata_llm.py`, Klasse `MasterdataRater`, mit dem Parameter `kind`. Die KI ändert nie Daten; ihre Vorschläge sind Kandidaten, die der Nutzer bestätigen muss.

- **Schalter:** `FEATURE_CORRESPONDENT_LLM` gilt für alle drei Arten. Lector hat den Namen nicht geändert, damit vorhandene Konfiguration gültig bleibt. Das Modell steht in `CORRESPONDENT_LLM_MODEL`. Ohne Schlüssel oder mit `false` läuft nur der Namensvergleich, und dann geht nichts an einen externen Dienst.
- **Gesendet wird:** je Eintrag die ID, der Name und die Dokumentzahl als Zeile (`id | Name | Dokumente`), dazu die Gruppen des Namensvergleichs. Keine Dokumentinhalte.
- **Obergrenze:** `MAX_ENTRIES` ist 2000. Darüber geht nur die Liste der Einträge aus den Namensgruppen an die API.
- **Prompt je Art:**
  - Korrespondenten: gleich heißt dieselbe Organisation oder Person.
  - Dokumenttypen: gleich heißt dieselbe Art von Dokument (Schreibvariante, Singular und Plural, Abkürzung).
  - Tags: gleich heißt dieselbe Bedeutung, eine Schreibvariante oder ein Name mit angehängtem Begründungstext eines Werkzeugs. Verwandte, aber verschiedene Begriffe (etwa `lebensmittel` und `rewe`) gelten als verschieden. Namen mit Zeilenumbrüchen stehen in Anführungszeichen, die Umbrüche als `\n`.
  - Bei Tags soll `keep_id` auf den Eintrag mit dem sauberen Namen zeigen, also ohne angehängten Begründungstext.
- **Antwort:** Das Urteil meldet die KI über das Werkzeug `report_groups` je Gruppe mit IDs, Urteil (`gleich`, `verschieden`, `unsicher`), Konfidenz, Begründung und `keep_id`. Unbekannte IDs, Gruppen unter zwei Einträgen und eine `keep_id` außerhalb der Gruppe verwirft Lector.
- **Fehler:** Eine Zeitüberschreitung, ein Fehler der API oder eine Antwort ohne Werkzeugaufruf ergibt einen Fehler der Suche; die Seite zeigt dann den Namensvergleich und den Grund.

## Weboberfläche

Alle Routen antworten ohne Archiv und bei unbekannter Art mit 404. Fehler des Dienstes zeigen die Seite mit Meldung: fehlende Rechte 403, Paperless-Fehler 502, fehlender Eintrag, Konflikt und geschützter Eintrag 409.

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/archiv/stammdaten` | Weiterleitung auf `/archiv/stammdaten/korrespondenten` |
| GET | `/archiv/stammdaten/{art}` | Seite mit Reitern; `art` ist `korrespondenten`, `dokumenttypen` oder `tags` |
| POST | `/archiv/stammdaten/{art}/suchen` | Suche starten |
| GET, POST | `/archiv/stammdaten/{art}/zusammenfuehren` | Rückfrage und Ausführen |
| POST | `/archiv/stammdaten/{art}/ablehnen` | Gruppe als „kein Duplikat“ markieren |
| POST | `/archiv/stammdaten/{art}/ablehnungen/{key}/zuruecknehmen` | Markierung zurücknehmen |
| POST | `/archiv/stammdaten/{art}/protokoll/{id}/rueckgaengig` | Rückgängig |

- **`/archiv/stammdaten`** leitet mit 307 auf den Bereich Korrespondenten weiter.
- **Alte Adressen:** `/archiv/korrespondenten` und `/archiv/korrespondenten/zusammenfuehren` leiten mit 301 und gleicher Query auf die neue Adresse weiter. Die alten POST-Routen entfallen; sie werden nur aus der eigenen Seite aufgerufen.
- Die Bereiche Korrespondenten, Dokumenttypen und Tags haben je eigene Kandidaten, Protokoll und Merkliste.
- Bei Tags zeigt jede Zeile die Farbe (nur gültiges `#rrggbb`) und, falls vorhanden, Ober-Tag und Posteingangs-Kennzeichen. Zeilenumbrüche in Namen erscheinen als „⏎“.
- Ein Protokolleintrag lässt sich nur unter seiner eigenen Art rückgängig machen; sonst 404.
- Bei Tags zählt die Rückfrage Dokumente mit beiden Tags einmal; „umzuhängen“ sind nur Dokumente, die den bleibenden Tag noch nicht tragen.
- Der Link im Archiv heißt „Stammdaten zusammenführen“.

## Rollback

Vor einem Rollback auf ein Image ohne diese Funktion in SQLite die Zeilen mit `kind <> 'correspondent'` aus `correspondent_merges` und `correspondent_not_duplicates` sichern und löschen. Die ältere Version liest die Merkliste-Schlüssel mit Präfix nicht und würde Protokolle aller Arten als Korrespondenten anzeigen. Nach einem erneuten Update zeigt der Bereich Korrespondenten den alten Suchlauf, bis man neu sucht.

## Datenhaltung

Die Tabellen in `app/db.py` behalten ihre Namen, auch wenn sie nicht mehr nur Korrespondenten enthalten. Das Umbenennen in SQLite bräuchte eine Kopie und brächte nichts.

- **`correspondent_merges`** (Protokoll): neue Spalte `kind` (`TEXT NOT NULL DEFAULT 'correspondent'`). Bestehende Zeilen gelten als Korrespondenten. Spalten sonst: `created_at`, `user`, `target_id`, `target_name`, `sources_json` (Einstellungen der wegfallenden Einträge; bei Tags zusätzlich `had_target` je Eintrag), `moved_json` (`{Quell-ID: [Dokument-IDs]}`), `status` (`laeuft`, `fertig`, `teilweise`, `rueckgaengig`), `error`, `undone_at`, `undo_result_json`.
- **`correspondent_not_duplicates`** (Merkliste): neue Spalte `kind`. Der Schlüssel der Korrespondenten bleibt wie bisher. Bei den anderen Arten steht der Art-Name vor dem Schlüssel (`document_type:…`, `tag:…`), damit sich die Arten nicht vermischen (`_not_duplicate_key` in `app/repository.py`).
- **`masterdata_candidate_runs`** (letzte Suche): Primärschlüssel `kind`, Spalten `created_at`, `groups_json`, `ai_status`, `ai_error`. Beim Start übernimmt Lector den bisherigen Lauf aus `correspondent_candidate_runs` als Art `correspondent`, falls es dafür noch keinen Eintrag gibt (`INSERT OR IGNORE`).
- Neue Spalten und die neue Tabelle entstehen über `_MIGRATIONS` bzw. `CREATE TABLE IF NOT EXISTS` in `app/db.py`.
- Lectors Rechnungsdaten (`paperless_invoices.correspondent`) speichern nur Namen von Korrespondenten. Für Dokumenttypen und Tags gibt es dort nichts nachzuziehen.

**Rollback:** Ein älteres Image stört sich an den neuen Spalten und der Tabelle nicht. Zusammenführungen von Tags und Dokumenttypen kann es aber nicht rückgängig machen (Design, Migrationsplan).

## Module und Weiterleitungen

| Datei | Aufgabe |
|---|---|
| `app/masterdata_kinds.py` | `MasterKind` je Art: Paperless-Pfad, Dokumentfilter, Sammeländerung, Felder für das Wiederanlegen, Name des Namenscaches |
| `app/masterdata_merge.py` | `MasterdataMergeService`: Vorschau, Zusammenführen, Rückgängig, Suche, Merkliste, letzte Suche |
| `app/masterdata_candidates.py` | Namensvergleich, Gruppen, Zusammenführen von Namensgruppen und KI-Gruppen, Sortierung |
| `app/masterdata_llm.py` | KI-Bewertung `MasterdataRater` mit Prompt je Art |
| `app/paperless.py` | Lesen je Art, Dokument-IDs, Sammeländerungen, Anlegen und Löschen |
| `app/repository.py`, `app/db.py` | Protokoll, Merkliste, letzte Suche, Tabellen und Migration |
| `app/correspondent_merge.py`, `app/correspondent_candidates.py`, `app/correspondent_llm.py` | Weiterleitungen auf die Module oben unter den alten Namen (Korrespondenten als Vorgabe) |

Die Weiterleitungen sorgen dafür, dass bestehende Importe und die Tests der Korrespondenten unverändert laufen.

## Konfiguration

- Keine neue Variable.
- Geschützte Namen: `PAPERLESS_INVOICE_DOCTYPE`, `SEVDESK_TAG`, `TAG_SEVDESK_DONE`, `TAG_PAID` (siehe oben).
- KI: `FEATURE_CORRESPONDENT_LLM` und `CORRESPONDENT_LLM_MODEL` gelten für alle Arten.

Vollständige Liste: [../konfiguration.md](../konfiguration.md).

## Paperless-Rechte

Das Token braucht in Paperless für jede Art:

- Lesen mit Berechtigungen: `GET /api/{pfad}/?full_perms=true` (`pfad` ist `correspondents`, `document_types` oder `tags`),
- Dokumente per Sammeländerung ändern: `POST /api/documents/bulk_edit/` mit `set_correspondent`, `set_document_type` oder `modify_tags`,
- Anlegen für Rückgängig: `POST /api/{pfad}/`,
- Löschen des wegfallenden Eintrags: `DELETE /api/{pfad}/{id}/`.

Die Sammeländerung ist asynchron; Lector wartet auf den Auftrag. Eine Ablehnung wegen fehlender Rechte zeigt Lector als „In Paperless fehlt die Berechtigung (403).“

Vor dem ersten echten Zusammenführen von Tags oder Dokumenttypen ist zu prüfen, dass das Token diese Einträge löschen und Dokumente per Sammeländerung ändern darf (Aufgabe 5.1 des Changes).

## Fehlerbilder

| Fehler | Ursache | Verhalten |
|---|---|---|
| Fehlende Rechte (403) | Das Token darf löschen oder ändern nicht | Der Lauf stoppt. Bereits umgehängte Dokumente stehen im Protokoll, Status `teilweise`. Rückgängig hängt sie zurück. |
| Paperless-Fehler | Sammeländerung scheitert, Auftrag läuft zu lange, Paperless nicht erreichbar | Status `teilweise`. Ein Eintrag mit verbliebenen Dokumenten wird nicht gelöscht. |
| Eintrag fehlt | Ein beteiligter Eintrag ist in Paperless inzwischen weg | Kein Protokoll, Abbruch mit dem Hinweis, die Suche neu zu starten. |
| Unter-Tags, Posteingang, geschützter Eintrag | Auswahl verletzt eine Regel | Keine Änderung; die Meldung nennt den Grund. |
| Konflikt | Zweiter Lauf im selben Prozess, Ziel und Quelle identisch, Protokoll schon rückgängig gemacht | Keine Änderung. |
| Rückgängig schlägt fehl | Paperless-Fehler während des Rückgängig-Laufs | Der vorherige Status (`fertig` oder `teilweise`) wird wiederhergestellt. |

## Grenzen

- **Umbenennen** von Stammdaten, **Speicherpfade** und **Custom Fields** (außer Lectors eigenen) bleiben in Paperless. Lector löscht einen Eintrag nur als letzten Schritt eines Zusammenführens.
- **Tag-Hierarchie:** Lector verschiebt Tags nicht in der Hierarchie.
- **Regeln, Workflows, Mail-Regeln und gespeicherte Ansichten** in Paperless prüft Lector nicht. Sie verlieren den Bezug, wenn der wegfallende Eintrag gelöscht wird. Das gilt für alle drei Arten.
- **Neue IDs nach Rückgängig:** Paperless-Links oder Regeln mit der alten ID laufen ins Leere und sind in Paperless neu zu setzen. Die Dokumente stimmen wieder.
- **Sperre pro Prozess:** Die Sperre gilt nur innerhalb eines Lector-Prozesses.
- **Keine laufende Übernahme aus Paperless:** Was sich in Paperless ändert, erscheint erst bei der nächsten Suche oder Rückfrage.
- **Keine Schnittstelle und keine App:** Die JSON-Schnittstelle unter `/api/v1` und die iOS-App kennen das Zusammenführen nicht (bewusst nicht vorgesehen, siehe Proposal).
- **Lauf gegen Paperless:** Die Tag- und Dokumenttyp-Abläufe sind in Tests abgedeckt. Ein Lauf gegen die echte Paperless-Instanz steht aus (Aufgabe 5.2 des Changes).
- Die Suche läuft synchron. Mit KI kann sie bis zu 60 Sekunden dauern.

## Verwandte Dokumente

- [korrespondenten-zusammenfuehren.md](korrespondenten-zusammenfuehren.md): kurzer Verweis auf diese Seite
- [metadaten-pflege.md](metadaten-pflege.md): Bearbeiten der Stammdaten an Dokumenten und die Grenze zu Paperless
- [../../PRODUCT.md](../../PRODUCT.md): Produktgrenze
