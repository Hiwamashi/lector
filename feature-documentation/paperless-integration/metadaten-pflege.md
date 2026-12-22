# Metadaten-Pflege: Paperless-Dokumente in Lector bearbeiten

**Module:** `app/paperless.py` (`patch_document`, `create_correspondent`, `create_document_type`, `create_tag`, `delete_note`, `delete_document`, `PaperlessDocument.modified`, `NoteEntry.id`, `PaperlessFieldError`), `app/paperless_sync.py` (`MetadataForm`, `EditView`, `MetadataError`, `load_edit_view`, `save_metadata`, `add_note`, `delete_note`, `load_delete_info`, `delete_document`), `app/repository.py` (`forget_paperless_document`, `find_by_hash_active`), `app/db.py` (Spalte `documents.paperless_deleted_at`, Ereignis `paperless_deleted`), `app/main.py` (Routen), Vorlagen der Dokumentansicht, `app/static/app.js`, `app/static/app.css`.

**Vorlagen:** `app/templates/partials/paperless_doc_body.html` (lesende Ansicht mit „Bearbeiten“, Notizen, „Dokument löschen“ und Rückfragen über `?frage=`), `app/templates/partials/paperless_edit_form.html` (Bearbeiten-Formular).

**Tests:** `tests/test_paperless_schreiben.py` (Client), `tests/test_repository_loeschen.py` (Aufräumen, Dublettenprüfung, Migration), `tests/test_metadaten_pflege.py` (Ablauf in `PaperlessSync`), `tests/test_metadaten_web.py` (Routen), `tests/test_app_js_metadaten.py` (Seitenleiste, Tag-Filter, Rückfragen).

## Zweck

Lector bearbeitet Titel, Ausstellungsdatum, Korrespondent, Dokumenttyp, Tags und Archivnummer (ASN) eines Paperless-Dokuments direkt in der Dokumentansicht. Notizen lassen sich hinzufügen und löschen. Ein Dokument kann Lector in den Papierkorb von Paperless verschieben. Alle Schreibzugriffe laufen über `PAPERLESS_TOKEN`.

Aufbauend auf der lesenden Dokumentansicht ([dokumentansicht.md](dokumentansicht.md)). Die Grenze zwischen Lector und Paperless steht in [PRODUCT.md](../../PRODUCT.md).

Nicht Teil dieses Features:

- Custom Fields außer Lectors eigenen Feldern (Empfänger, Rechnungsfelder). Sie bleiben lesend.
- Umbenennen und Löschen von Stammdaten (Korrespondenten, Dokumenttypen, Tags) sowie das Zusammenführen von Tags und Dokumenttypen. Korrespondenten lassen sich seit `korrespondenten-zusammenfuehren` in Lector zusammenführen, siehe [korrespondenten-zusammenfuehren.md](korrespondenten-zusammenfuehren.md).
- Regeln, Berechtigungen und Eigentümer von Dokumenten.
- Mehrfachbearbeitung mehrerer Dokumente auf einmal.
- Ein eigenes Änderungsprotokoll in Lector. Paperless führt den Verlauf selbst.
- Bearbeiten von Notizen. Paperless kennt das nicht; es gibt nur Hinzufügen und Löschen.

## Freischaltung

Gilt wie für die Dokumentansicht: Die Funktion braucht `PAPERLESS_URL` und `PAPERLESS_TOKEN` (`PaperlessSync.view_enabled`). `FEATURE_PAPERLESS_SYNC` ist dafür nicht nötig. Fehlen die Angaben, antworten alle Routen unten mit 404.

## Bearbeitbare Felder

| Feld | Eingabe | Übertragen an Paperless |
|---|---|---|
| Titel | Text. Leer ist nicht erlaubt. | `title` |
| Datum | `YYYY-MM-DD` | `created`, nur als Datum |
| Korrespondent | Name mit Vorschlagsliste. Leer heißt „kein“. | `correspondent` (Name wird auf die ID abgebildet) |
| Dokumenttyp | Name mit Vorschlagsliste. Leer heißt „kein“. | `document_type` (Name wird auf die ID abgebildet) |
| Tags | Häkchenliste aller Tags mit Filterfeld, dazu „Neue Tags“ (durch Komma getrennt) | `tags` als vollständige Liste |
| Archivnummer (ASN) | Nicht-negative ganze Zahl. Leer heißt „keine“. | `archive_serial_number` (Zahl oder leer) |

Übertragen wird nur, was sich gegenüber dem beim Öffnen gezeigten Stand geändert hat. Die Tag-Liste geht vollständig, aber nur, wenn sich die Auswahl geändert hat. Korrespondent und Dokumenttyp lassen sich leeren.

Die Werte stehen beim Öffnen im Formular als `orig_*`-Felder, dazu der Änderungszeitpunkt `modified`. Der Server vergleicht die Eingabe mit diesen Werten.

## Abläufe

### Bearbeiten

1. `GET /paperless/{id}?edit=1` (oder `/fragment/paperless/{id}?edit=1`) zeigt das Formular mit dem aktuellen Stand aus Paperless. „Abbrechen“ führt zur lesenden Ansicht.
2. Speichern sendet `POST /paperless/{id}/metadaten`.
3. Lector prüft die Eingabe: Titel nicht leer, Datum gültig, ASN leer oder eine nicht-negative ganze Zahl. Ein Fehler stoppt das Speichern. Das Formular zeigt die Meldung am Feld, die übrigen Eingaben bleiben.
4. Lector bildet den Diff. Ohne Änderung wird nichts an Paperless gesendet.
5. Lector liest das Dokument neu und prüft den Änderungszeitpunkt (siehe „Konflikt“).
6. Neue Namen werden aufgelöst oder bestätigt (siehe „Neue Stammdaten“).
7. Lector sendet `PATCH /api/documents/{id}/` nur mit den geänderten Feldern.
8. Nach Erfolg zeigt die Ansicht den Stand, den Paperless zurückmeldet.

Meldet Paperless einen Feldfehler (400), zeigt Lector ihn am Formularfeld. Beispiel: Die Archivnummer ist schon vergeben. Paperless nennt das Feld `archive_serial_number`, im Formular steht es als „Archivnummer“.

### Konflikt mit Änderungen in Paperless

- Beim Öffnen merkt sich das Formular den Änderungszeitpunkt `modified`, den Paperless meldet.
- Unmittelbar vor dem Speichern liest Lector das Dokument neu. Weicht `modified` ab, speichert Lector nicht.
- Die Antwort ist 409. Das Formular zeigt den aktuellen Stand aus Paperless. Die Eingaben des Nutzers bleiben stehen. Bei jedem abweichenden Feld steht „in Paperless jetzt: …“ mit dem aktuellen Wert.
- Das Formular enthält danach den neuen `modified`-Stand. Ein zweites Speichern überschreibt die Änderung in Paperless bewusst.

Restrisiko: Paperless kennt keine bedingte Schreibanfrage (If-Match). Zwischen dem Neulesen und dem PATCH bleibt ein Fenster von Sekundenbruchteilen. Der Diff auf geänderte Felder begrenzt es zusätzlich.

### Neue Stammdaten

- Lector gleicht Korrespondent, Dokumenttyp und Tags ohne Rücksicht auf Groß- und Kleinschreibung mit dem Namens-Cache ab (`casefold`). Ist ein Name unbekannt, lädt Lector die Liste einmal neu.
- Bleibt ein Name unbekannt, speichert Lector nicht, sondern antwortet mit 422. Das Formular listet die neuen Einträge („Korrespondent: X“, „Tag: Y“) und bietet das Häkchen `neu_bestaetigt` an.
- Mit JavaScript markiert die Ansicht Namen, die nicht in der Vorschlagsliste stehen, als „neu“.
- Nach Bestätigung legt Lector den Eintrag mit `POST /api/correspondents/`, `/api/document_types/` oder `/api/tags/` an, mit `matching_algorithm: 0` („Keine“). Der neue Eintrag ordnet also keine Dokumente automatisch zu. Der Namens-Cache dieser Art wird danach ungültig gemacht.
- Anlegen und PATCH sind nicht gemeinsam abgesichert. Schlägt der PATCH nach dem Anlegen fehl, bleibt der leere Eintrag in Paperless bestehen.
- Lehnt Paperless das Anlegen ab, ändert Lector das Dokument nicht und zeigt den Fehler samt den Eingaben.

### Notizen

- **Hinzufügen:** `POST /paperless/{id}/notizen` mit dem Feld `text`. Ein leerer oder nur aus Leerzeichen bestehender Text wird mit 422 abgelehnt.
- **Löschen:** `POST /paperless/{id}/notizen/{note_id}/loeschen`. Ohne `bestaetigt=1` kommt zuerst eine Rückfrage. Lector sendet dann `DELETE /api/documents/{id}/notes/?id={note_id}`.
- Die Notiz-ID stammt aus dem Feld `id` der Notiz-Antwort von Paperless (`NoteEntry.id`).
- Mit JavaScript fragt `confirm()` vor dem Löschen. Ohne JavaScript übernimmt die Rückfrageseite.

### Löschen

- `POST /paperless/{id}/loeschen`. Ohne `bestaetigt=1` zeigt Lector eine Rückfrageseite mit dem Titel des Dokuments und dem Hinweis, dass das Dokument in den Papierkorb von Paperless wandert. Ist das Dokument als Rechnung nach SevDesk exportiert, weist die Rückfrage darauf hin (`load_delete_info`).
- Eine Titeleingabe verlangt Lector nicht. Die Rückfrage und der Papierkorb von Paperless fangen den Fehlklick ab.
- Lector sendet `DELETE /api/documents/{id}/`. Erst nach Erfolg räumt Lector eigene Bezüge auf, in einer Transaktion (`forget_paperless_document`):
  - Rechnungen zu dieser Paperless-ID (`paperless_invoices`) samt `invoice_events` und `invoice_voucher_matches` werden gelöscht. Die Rechnung verschwindet aus der Rechnungsliste.
  - Der zwischengespeicherte Empfänger (`document_recipients`) wird gelöscht.
  - Die Lector-Vorgänge (`documents`) mit dieser Paperless-ID erhalten `paperless_deleted_at` und das Ereignis `paperless_deleted` („In Paperless gelöscht (Paperless-ID N)“). Die Paperless-ID bleibt stehen.
- Vorgänge mit `paperless_deleted_at` zählen nicht als Dublette (`find_by_hash_active`). Dieselbe Datei wird beim nächsten Eingang erneut verarbeitet.
- Antwort: Für Anfragen der Seitenleiste setzt der Server den Header `X-Lector-Panel: closed`. Die Leiste schließt sich, und die Liste lädt neu. Ohne JavaScript leitet der Server auf die Liste zurück (`back`) bzw. auf `/archiv`.
- Schlägt das Löschen in Paperless fehl, bleibt alles in Lector unverändert, und die Fehlermeldung erscheint.
- Ein SevDesk-Beleg bleibt beim Löschen bestehen. Lector löscht ihn nicht.
- Im Papierkorb von Paperless bleibt das Dokument erhalten, bis es dort endgültig gelöscht wird. Paperless leert den Papierkorb nach `PAPERLESS_EMPTY_TRASH_DELAY` Tagen (Standard 30). Bis dahin lässt sich das Dokument in Paperless wiederherstellen; Lectors aufgeräumte Bezüge (Rechnung, Empfänger) kommen dann über den normalen Abgleich zurück.

## Rechte des PAPERLESS_TOKEN

Die Funktion schreibt mit dem Dienst-Token. Dafür braucht es in Paperless Schreibrechte auf:

- Dokumente: `PATCH /api/documents/{id}/` und `DELETE /api/documents/{id}/`
- Notizen: Hinzufügen und `DELETE /api/documents/{id}/notes/?id=…`
- Korrespondenten, Dokumenttypen und Tags: Anlegen über `POST`
- Für das Zusammenführen von Korrespondenten zusätzlich: Sammeländerung der Dokumente (`POST /api/documents/bulk_edit/`) und Löschen von Korrespondenten (`DELETE /api/correspondents/{id}/`), siehe [korrespondenten-zusammenfuehren.md](korrespondenten-zusammenfuehren.md)

In Paperless erscheint der Token-Nutzer als Urheber der Änderung.

Verweigert Paperless den Zugriff (403), zeigt Lector „Lectors Paperless-Zugang darf das nicht.“ und ändert nichts.

TODO: Die genauen Paperless-Berechtigungen des Tokens und die Paperless-Version auf dem NAS prüfen. Das Design nennt Paperless ab Version 2.16 als Annahme, weil dort `created` als Datum gespeichert wird. Der Rollout-Schritt prüft das vorab.

Fehlerantworten im Schreibpfad:

- 400 mit Feldfehler (z. B. doppelte ASN): Meldung am Feld, Antwort 422, Eingaben bleiben.
- 403: „Lectors Paperless-Zugang darf das nicht.“, Antwort 403.
- 404 beim Löschen: Das Dokument gilt als bereits gelöscht. Lector räumt seine Bezüge auf und schließt die Seitenleiste.
- Andere HTTP-Fehler und Verbindungsfehler: Der allgemeine Handler zeigt „Paperless ist derzeit nicht erreichbar“; in Lector ändert sich nichts.

Die Seitenleiste erkennt Formularfehler am Header `X-Lector-Panel: form` und zeigt dann das Formular mit Fehlern statt eines Hinweises.

## Protokoll

Lector schreibt bei jedem Speichern, Hinzufügen und Löschen von Notizen sowie beim Löschen eines Dokuments eine Zeile in das Anwendungslog (`logger.info`):

- Paperless-ID,
- Namen der geänderten Felder,
- angemeldeter Nutzer.

Titel, Notizentext, Tag- und Korrespondentnamen stehen nicht im Log.

Ohne Anmeldung (`AUTH_MODE=none`) steht im Log `nutzer=anonym`.

Bei `AUTH_MODE=none` kann jeder, der die Oberfläche im LAN erreicht, Dokumente ändern und löschen. Das gilt ebenso für den Empfänger heute (siehe [web-zugang.md](../web-zugang.md)).

## Grenzen

- Lector ändert keine Custom Fields außer Lectors eigenen Feldern.
- Lector benennt Stammdaten nicht um und löscht sie nicht. Zusammengeführt werden nur Korrespondenten (siehe [korrespondenten-zusammenfuehren.md](korrespondenten-zusammenfuehren.md)); Tags und Dokumenttypen führt Lector nicht zusammen.
- Neue Stammdaten entstehen ohne Zuordnung. Paperless ordnet sie nicht automatisch Dokumenten zu, und Lector tut das ebenfalls nicht. Die Zuordnung pflegt man in Paperless oder von Hand in Lector.
- Ein gelöschtes Dokument bleibt im Papierkorb von Paperless, bis Paperless es endgültig entfernt. Lector hat darauf keinen Einfluss.
- Ein Änderungskonflikt entsteht nur, wenn jemand zwischen Öffnen und Speichern in Paperless ändert. Eine Änderung in Paperless wird also nicht laufend übernommen.

## Offen

- Sichtprüfung im Browser am echten Bestand (Abnahme, Task 4.3).
- Rollout: Merge, Image-Build und Aktualisierung auf dem NAS. Vorab Token-Rechte und Paperless-Version prüfen.
