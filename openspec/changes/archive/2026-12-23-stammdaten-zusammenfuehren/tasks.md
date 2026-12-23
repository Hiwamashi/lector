# Tasks

Prüfbefehle: `uv run pytest -q -p no:cacheprovider` (gezielt, ganze Suite am Ende einer Gruppe) und
`uv run ruff check`. Kein `ruff format` über fremde Dateien.

## 1. Paperless-Zugriff (D2)

- [x] 1.1 Im Quelltext von Paperless-ngx v3.6.2 klären:
  - Feldnamen von Tags (Ober-Tag, Farbe, `is_inbox_tag`, Kinder) und Dokumenttypen in Lesen und
    Anlegen.
  - Parameter von `set_document_type` und `modify_tags`.
  - Dokumentfilter `document_type__id` und `tags__id__all`.

  Prüfen: Befund in `design.md` unter D2 vermerkt, D2 bei Abweichung angepasst.
- [x] 1.2 `PaperlessClient` um Lesen mit Einstellungen, Dokument-IDs je Eintrag, Sammeländerung,
  Anlegen und Löschen für Dokumenttypen und Tags erweitern, über eine gemeinsame Beschreibung je Art.
  Prüfen: Tests im erweiterten `FakePaperless` für beide Arten, darunter `modify_tags` mit
  Ober-Tags und das Warten auf den Auftrag.

## 2. Dienst verallgemeinern (D1, D3–D5, D7)

- [x] 2.1 Spalte `kind` in `correspondent_merges` und `correspondent_not_duplicates`, Tabelle
  `masterdata_candidate_runs` mit Übernahme des bisherigen Laufs; Repository-Methoden mit Art.
  Prüfen: Tests für Migration einer bestehenden Datenbank und Trennung der Arten.
- [x] 2.2 Dienst auf `MasterKind` umstellen. Module umbenennen, Weiterleitungen unter den alten
  Namen. Prüfen: Alle bisherigen Tests in `tests/test_korrespondenten_*.py` laufen unverändert grün.
  Neue Tests decken Dokumenttypen mit Zusammenführen und Rückgängig ab.
- [x] 2.3 Geschützte Einträge nach D5 in Vorschau und Ausführen. Prüfen: Tests für geschütztes Tag
  als Quelle (abgelehnt), als Ziel (erlaubt), geschützten Dokumenttyp und abweichend konfigurierte
  Namen.
- [x] 2.4 Tag-Regeln nach D3: Unter-Tags, Posteingang, Ober-Tags in der Vorschau, `had_target` im
  Protokoll. Prüfen: Tests für jede Ablehnung, für ein Dokument mit beiden Tags und für den Hinweis
  auf Ober-Tags.
- [x] 2.5 Rückgängig für Tags nach D4. Prüfen: Tests für beide Fälle der Spec. Dazu Ober-Tag
  inzwischen gelöscht, bleibender Tag mit neuen Unter-Tags (Abnehmen übersprungen, genannt) und den
  Hinweis zu mit angehängten Ober-Tags.

## 3. Kandidaten und KI je Art (D6)

- [x] 3.1 Namensvergleich mit Art: Rechtsformen nur bei Korrespondenten. KI-Prompt je Art mit der
  Abgrenzung für Tags und `keep_id` auf den sauberen Namen. Prüfen: Tests für „rewe“ ↔ „rewe\n\nWait“
  als Namensgruppe. Ein Prompt-Test je Art. Die Korrespondenten-Tests bleiben unverändert.

## 4. Weboberfläche und Doku (D8)

- [x] 4.1 Routen nach D8, Weiterleitung der alten Adressen, Rückgängig nur unter der eigenen Art.
  Prüfen: Tests in `tests/test_korrespondenten_web.py` (angepasst auf die neuen Pfade, alte Pfade
  als Weiterleitung) und neue Tests für Dokumenttypen und Tags.
- [x] 4.2 Templates mit Reitern, Kennzeichnung geschützter Einträge, Farbe, Ober-Tag und Posteingang
  bei Tags, Hinweise in der Rückfrage. Link im Archiv umbenannt. Prüfen: Sichtprüfung nach dem
  Rollout bei 1440 und 390 px, hell und dunkel. HTML-Tests für Kennzeichnung und Hinweise.
- [x] 4.3 Doku aktualisieren:
  - `korrespondenten-zusammenfuehren.md` zu `stammdaten-zusammenfuehren.md` erweitern, alter
    Name als kurzer Verweis.
  - `metadaten-pflege.md`, `PRODUCT.md` und `CLAUDE.md` mit der neuen Grenze.
  - `prd/PROGRESS.md` mit eigenem Abschnitt.

  Prüfen: Die ganze Suite ist grün, und `ruff check` ist sauber.

## 5. Rollout und Abnahme

- [x] 5.1 PR, Merge nach Freigabe, Image, Komodo. Prüfen: Die Seite lädt alle drei Bereiche, und die
  Tag-Suche zeigt die Tags mit Begründungstext als Kandidaten.
- [x] 5.2 Abnahme mit dem Nutzer: die Tags mit Begründungstext bereinigen, Rückgängig bei einem Tag
  ausprobieren. Prüfen: Ergebnis in `prd/PROGRESS.md`.

## Workflow follow-up

- Danach archivieren (`openspec archive stammdaten-zusammenfuehren -y`).
