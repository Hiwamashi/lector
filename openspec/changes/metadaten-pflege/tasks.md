## 1. Paperless-Client und Datenhaltung

- [ ] 1.1 `PaperlessDocument.modified` und `NoteEntry.id` mitlesen; `patch_document`, `create_correspondent`, `create_document_type`, `create_tag` (jeweils `matching_algorithm: 0`), `delete_note`, `delete_document` in `app/paperless.py`; Feldfehler aus 400-Antworten als eigene Ausnahme mit Feldname
- [ ] 1.2 Spalte `documents.paperless_deleted_at` (ALTER TABLE in `app/db.py`), Event `paperless_deleted`, `find_by_hash_active` ignoriert gelöschte; Repository-Methode `forget_paperless_document(paperless_id)` räumt Rechnung, abhängige Zeilen und Empfänger-Cache in einer Transaktion ab
- [ ] 1.3 Tests: Client (PATCH-Payload, Anlegen, Löschen, Feldfehler) und Repository (Aufräumen, Dublettenprüfung nach dem Löschen)

## 2. Ablauf in PaperlessSync

- [ ] 2.1 `load_edit_view`: Ansicht plus Formularwerte, `modified` und Stammdatenlisten
- [ ] 2.2 `save_metadata`: Eingaben prüfen, Diff zu `orig_*`, Neulesen und Konfliktprüfung (D3), Namen auflösen und fehlende Stammdaten anlegen (D4), PATCH, Cache ungültig machen, Log ohne Inhalte (D8)
- [ ] 2.3 `add_note`, `delete_note`, `delete_document` mit Aufräumen erst nach Erfolg (D6)
- [ ] 2.4 Tests für Diff, Konflikt, neue Stammdaten, Schreibweise, Validierung, ASN-Dublette, Löschen samt Aufräumen und Fehlerfälle

## 3. Web-Oberfläche

- [ ] 3.1 Routen in `app/main.py`: `?edit=1` für Seite und Fragment, `POST /paperless/{id}/metadaten`, `/notizen`, `/notizen/{note_id}/loeschen`, `/loeschen` mit Rückfrage; Antworten 303/409/422 wie D2, D3, D7
- [ ] 3.2 Vorlagen: Bearbeiten-Formular (Datalists, Tag-Checkboxen mit Filter, „Neue Tags“, Konflikthinweise), Notiz-Formular und Löschen-Knöpfe, Rückfrageseiten; „Bearbeiten“ und „Löschen“ in der lesenden Ansicht
- [ ] 3.3 `app/static/app.js`: Tag-Filter, Kennzeichnung neuer Namen, `confirm()` für Löschen, Liste nach Speichern neu laden, `X-Lector-Panel: closed` behandeln; `app.css` für Formular hell/dunkel und Handybreite
- [ ] 3.4 Web-Tests (Seite, Fragment, Konflikt 409, Fehler 422, Löschen schließt Leiste) und JS-Tests im Stil von `test_app_js_panel.py`

## 4. Doku und Rollout

- [ ] 4.1 `feature-documentation/paperless-integration/metadaten-pflege.md` neu; `PRODUCT.md`, `CLAUDE.md` (Grenze neu ziehen), `feature-documentation/paperless-integration/dokumentansicht`-Doku und `prd/PROGRESS.md` nachziehen
- [ ] 4.2 Vor dem Rollout prüfen: Paperless-Version auf dem NAS und Rechte des Tokens (Ändern, Löschen, Stammdaten anlegen)
- [ ] 4.3 Rollout per Komodo und Abnahme im Browser: Titel ändern, neuen Tag anlegen, Konflikt provozieren, Notiz hinzufügen und löschen, Testdokument löschen und im Papierkorb von Paperless wiederfinden
