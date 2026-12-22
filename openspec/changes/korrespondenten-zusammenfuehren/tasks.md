# Tasks

Prüfbefehle: `uv run pytest -q -p no:cacheprovider` (gezielt einzelne Dateien, die ganze Suite am
Ende einer Gruppe) und `uv run ruff check`.

## 1. Paperless-Zugriff (D1)

- [x] 1.1 Gegen Paperless 3.6.2 klären, wie `bulk_edit` mit `set_correspondent` aufgerufen wird
  und was es zurückgibt. Ebenso klären: Filter `correspondent__id` und `id__in`, `fields=id`,
  `full_perms` bei `/api/correspondents/`, `DELETE /api/correspondents/{id}/`. Quelle ist nur
  lesend `/api/schema/` der Instanz oder der Quelltext von Version 3.6.2. Prüfen: Die Befunde stehen
  in `design.md` unter D1. Weicht etwas ab, wird D1 angepasst, bevor 1.2 beginnt.
- [x] 1.2 `PaperlessClient` um `list_correspondents_full`, `document_ids_for_correspondent`,
  `set_correspondent` (in Blöcken zu 500), `create_correspondent_full` und `delete_correspondent`
  ergänzen. 403 wird als eigene Fehlerart für fehlende Rechte erkennbar. Prüfen: neue Tests in
  `tests/test_korrespondenten_zusammenfuehren.py` mit einem erweiterten `FakePaperless`, das
  Korrespondenten-DELETE, Sammeländerung und Zähler kennt. Abgedeckt sind Paging, Blockbildung,
  403 und 400.

## 2. Kandidaten (D3, D4)

- [x] 2.1 Namensvergleich als reine Funktion: Vereinheitlichung, Gruppierung mit Union-Find, Regeln
  aus D3. Prüfen: Tests für Rechtsform, Satzzeichen, Präfix-Regel („Telekom“ ↔ „Telekom
  Deutschland GmbH“), Ähnlichkeitsschwelle, Mindestgröße 2, keine Gruppe bei „AG“ ↔ „AGB Service“.
- [x] 2.2 HTTP- und Wiederholungsteil aus `app/recipient_llm.py` in eine gemeinsame Hilfsfunktion
  ziehen. Prüfen: `tests/test_recipients.py` bleibt unverändert grün.
- [x] 2.3 `app/correspondent_llm.py` mit Tool `report_groups`, Prompt mit statischem und
  gecachtem Systemblock, Eingabe aus Einträgen und Gruppen, Obergrenze 2000, Prüfung der Antwort
  (unbekannte IDs, Gruppen unter 2, `keep_id` außerhalb). Prüfen: Tests mit `MockTransport` für
  Bewertung, zusätzliche KI-Gruppe, verworfene IDs, Fehler und Zeitüberschreitung (Ergebnis nur aus
  dem Namensvergleich). Geprüft wird auch, dass nur Namen und Zahlen gesendet werden.
- [x] 2.4 Konfiguration `FEATURE_CORRESPONDENT_LLM` (ohne Angabe an, sobald `ANTHROPIC_API_KEY`
  gesetzt ist) und `CORRESPONDENT_LLM_MODEL` mit Startvalidierung für ausdrückliches `true` ohne
  `ANTHROPIC_API_KEY`. Eintrag in `.env.example` und
  `feature-documentation/konfiguration.md`. Prüfen: Tests für die Startvalidierung, Doku nennt
  beide Variablen.

## 3. Speicherung, Zusammenführen und Rückgängig (D2, D5, D7, D8)

- [x] 3.1 Tabellen `correspondent_candidate_runs`, `correspondent_merges` und
  `correspondent_not_duplicates` im `SCHEMA`, dazu Repository-Methoden. Dazu gehört
  `rename_invoice_correspondents`. Prüfen: Tests mit `make_repo()` für Anlegen, Lesen, Status,
  Ausblenden als Teilmenge und Zurücknehmen.
- [x] 3.2 Ablauf Zusammenführen nach D2 mit Sperre, Protokoll vor dem Umhängen, erneutem Zählen vor
  dem Löschen, Rechnungsnamen und Cache. Prüfen: Tests für Erfolg (Dokumentzahl, Löschen, Namen in
  `paperless_invoices`), fehlschlagende Sammeländerung (kein Löschen, Status `teilweise`), 403
  beim Löschen (Meldung fehlende Berechtigung, Dokumente im Protokoll) und Restdokumente nach dem
  Umhängen.
- [x] 3.3 Rückgängig nach D8. Prüfen: Tests für vollständiges Rückgängig (Einstellungen
  wiederhergestellt, Dokumente zurück, Rechnungsnamen zurück), Dokument inzwischen anders zugeordnet
  (bleibt, wird genannt), Name existiert schon, bleibender Eintrag gelöscht (kein Rückgängig) und
  doppeltes Rückgängig.

## 4. Weboberfläche (D6, D9)

- [ ] 4.1 Routen unter `/archiv/korrespondenten` laut D9, nur bei aktivem Archiv und mit Anmeldung.
  Rückfrageseite mit frischen Zahlen und Zuordnungsregeln. `bestaetigt=1` ist Pflicht. Prüfen:
  Tests in `tests/test_korrespondenten_web.py` für Seite, Suche mit und ohne KI, Rückfrage, Abbruch
  ohne Änderung, Ausführen, Ablehnen, Zurücknehmen, Rückgängig und 404 ohne Archiv.
- [ ] 4.2 Template `correspondents_merge.html` im Stil des Archivs (`DESIGN.md`): Gruppen nach
  Urteil sortiert, Kontrollkästchen, Auswahl „bleibt“ mit Vorbelegung, Protokoll, abgelehnte Gruppen,
  Hinweis „Suche läuft“ beim Absenden. Link im Kopf der Archivseite. Prüfen: Sichtprüfung lokal bei
  1440 und 390 px, hell und dunkel; Tests prüfen Sortierung und Vorbelegung im HTML.
- [ ] 4.3 Doku: `feature-documentation/paperless-integration/korrespondenten-zusammenfuehren.md`
  (Ablauf, Rückgängig, Grenzen, Konfiguration). `metadaten-pflege.md`, `PRODUCT.md` und
  `CLAUDE.md` erhalten die neue Grenze, `prd/PROGRESS.md` einen eigenen Abschnitt. Prüfen:
  `rg -n "Zusammenführen folgt" PRODUCT.md CLAUDE.md feature-documentation` findet nichts mehr.
  `uv run pytest` und `uv run ruff check` sind grün.

## 5. Rollout und Abnahme

- [ ] 5.1 PR, Merge nach Freigabe, Image, Komodo (Pull und Deploy für `lector`). Vorher prüfen,
  dass Lectors Paperless-Token Korrespondenten löschen darf. Prüfen: Die Seite lädt auf dem NAS, und
  die Suche ohne KI zeigt Gruppen.
- [ ] 5.2 Abnahme mit dem Nutzer: KI-Bewertung aktiv, Suche, eine echte Dublette
  zusammenführen, Rückgängig ausprobieren und erneut zusammenführen, eine Gruppe als „kein Duplikat“
  markieren. Prüfen: Ergebnis in `prd/PROGRESS.md` vermerkt.

## Workflow follow-up

- Danach archivieren (`openspec archive korrespondenten-zusammenfuehren -y`).
- Später: Tags und Dokumenttypen zusammenführen, Schnittstelle und App.
