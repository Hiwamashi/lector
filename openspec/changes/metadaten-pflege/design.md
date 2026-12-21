# Design

## Context

Lector zeigt seit `paperless-dokumentansicht` und `dokument-archiv` jedes Paperless-Dokument an,
schreibt aber nur Lectors eigene Angaben (Empfänger als Select-Custom-Field, Rechnungsfelder,
SevDesk-Tag). `PaperlessClient` kennt `set_custom_fields`, `add_tags` und `add_note`. Ein
PATCH auf die Kernfelder, das Anlegen von Stammdaten (außer `ensure_tag`), das Löschen von
Notizen und das Löschen von Dokumenten fehlen. `PaperlessDocument` liest `modified` nicht mit.
Die Namenslisten liegen in `PaperlessSync._names` mit `NAME_CACHE_TTL` (600 s) zwischen.

Der Jacques-Fork hat das schon gebaut (`patch_document`, `delete_document`, Konfliktprüfung über
`modified` in `register_service.save`, Löschen nach Titeleingabe). Die Muster übernehmen wir. Das
Register- und Vertragsmodell des Forks übernehmen wir nicht.

Die Seitenleiste sendet Formulare mit `data-panel-form` per fetch und ersetzt danach ihren
Inhalt (`app.js`). Die Listen laden ihre Zeilen über `data-fragment` neu.

## Goals / Non-Goals

**Goals:**
- Titel, Datum, Korrespondent, Dokumenttyp, Tags und ASN in Lector pflegen, mit neuen Stammdaten
  beim Bearbeiten.
- Notizen hinzufügen und löschen. Dokumente in den Papierkorb verschieben.
- Keine stillen Überschreibungen paralleler Änderungen in Paperless.

**Non-Goals:**
- Custom Fields allgemein bearbeiten (nur Lectors eigene, wie bisher).
- Stammdaten umbenennen, zusammenführen, löschen; Regeln, Berechtigungen, Eigentümer.
  Das Zusammenführen folgt in `korrespondenten-zusammenfuehren`.
- Mehrfachbearbeitung mehrerer Dokumente auf einmal.
- App-Schnittstelle und iOS (folgt in `app-schnittstelle-alltag` und `ios-alltag`).
- Ein eigenes Änderungsprotokoll in Lector. Paperless führt den Verlauf selbst.

## Decisions

**D1 – Bearbeiten-Modus als eigenes Fragment.** `GET /fragment/paperless/{id}?edit=1` und
`/paperless/{id}?edit=1` liefern die Ansicht mit Formular statt `<dl>`. „Bearbeiten“ ist ein
Link, „Abbrechen“ führt zur lesenden Ansicht. Ohne JavaScript funktioniert alles als eigene
Seite. Verworfen: Inline-Bearbeiten pro Feld. Das bedeutet mehr Requests und mehr
Konfliktfälle.

**D2 – Speichern: `POST /paperless/{id}/metadaten`.** Das Formular trägt die Werte beim Öffnen
(`orig_*`) und `modified`. Der Server bildet den Diff zwischen Eingabe und `orig_*` und sendet
nur geänderte Felder per `PATCH /api/documents/{id}/`. Tags werden als vollständige Liste
gesendet, aber nur, wenn sie sich geändert haben. Antwort wie bei den übrigen Panel-Formularen:
303 auf das Fragment (lesend) bzw. 422 mit dem Formular und den Fehlern. Das Datum geht als
`created` im Format `YYYY-MM-DD` (Paperless ≥ 2.16 speichert `created` als Datum).

**D3 – Konfliktprüfung über `modified`.** `PaperlessDocument` bekommt `modified`. Vor dem PATCH
liest Lector das Dokument neu. Weicht `modified` vom Formularwert ab, antwortet Lector mit 409:
Felder, die der Nutzer nicht geändert hat, übernehmen den neuen Paperless-Stand; nur seine
geänderten Felder behalten die Eingabe und zeigen bei Abweichung „in Paperless jetzt: …“. Das
neue `modified` steckt im Formular, sodass ein zweites Speichern nur die markierten Felder
bewusst überschreibt. Paperless kennt kein If-Match, ein Restrisiko zwischen Lesen und PATCH
bleibt (Sekundenbruchteile). Der Diff aus D2 verkleinert es zusätzlich.

**D4 – Stammdaten-Auswahl.** Korrespondent und Dokumenttyp: `<input list>` mit `<datalist>` der
vorhandenen Namen. Ein leeres Feld bedeutet „keiner“. Tags: Checkbox-Liste aller Tags mit
Filterfeld (Vanilla-JS blendet nicht passende aus, ohne JS ist die Liste vollständig) und ein
Textfeld „Neue Tags“ (durch Komma getrennt). Ein Name wird beim Speichern ohne Rücksicht auf
Groß- und Kleinschreibung gegen den Namen-Cache aufgelöst, nach einem einmaligen Neuladen der
Liste. Unbekannte Namen legt Lector per `POST /api/{correspondents,document_types,tags}/` mit
`matching_algorithm: 0` (Keine) an. Danach macht Lector den Cache der Art ungültig. Das JS
markiert Namen, die nicht in der Datalist stehen, als „neu“. Ohne JS zeigt der Server bei
unbekannten Namen erst eine Bestätigung (422 mit Hinweis „wird neu angelegt“ und einem
Häkchen `neu_bestaetigt`). Ist die ASN geändert, prüft Lector vor dem Anlegen, ob ein anderes Dokument sie trägt (`asn_taken`), und bricht dann mit Feldfehler ab, ohne etwas anzulegen. Anlegen und PATCH sind nicht transaktional. Schlägt der PATCH
nach dem Anlegen fehl, bleibt der neue Eintrag in Paperless bestehen. Das ist harmlos, weil
er ohne Zuordnung angelegt wurde.

**D5 – Notizen.** `POST /paperless/{id}/notizen` (vorhandenes `add_note`) und
`POST /paperless/{id}/notizen/{note_id}/loeschen` → `DELETE /api/documents/{id}/notes/?id=…`.
`NoteEntry` bekommt die `id`. Die Rückfrage vor dem Löschen kommt per `confirm()` im JS. Ohne
JS übernimmt das eine Bestätigungsseite, wie bei den übrigen Rückfragen (`ask`).

**D6 – Löschen.** `POST /paperless/{id}/loeschen` mit `bestaetigt=1`. Ohne diesen Wert liefert
Lector die Rückfrage mit dem Titel und dem Hinweis auf den Papierkorb. Eine Titeleingabe wie im
Fork verlangen wir nicht: Lector hat einen Nutzer, und der Papierkorb hält das Dokument
30 Tage. `DELETE /api/documents/{id}/` verschiebt in den Papierkorb. Antwortet Paperless mit 404,
gilt das Dokument als bereits gelöscht. Erst nach Erfolg (oder 404) räumt
Lector auf, in einer Transaktion:
- `paperless_invoices` und abhängige Zeilen (`invoice_events`, `invoice_voucher_matches`)
  zu dieser `paperless_id` löschen.
- `document_recipients` zur `paperless_id` löschen.
- `documents` mit dieser `paperless_id`: neue Spalte `paperless_deleted_at` setzen, das
  Event `paperless_deleted` schreiben, die `paperless_id` bleibt zur Nachvollziehbarkeit
  stehen.

`find_by_hash_active` ignoriert Vorgänge mit `paperless_deleted_at`. Ein Neuscan läuft also
wieder durch. Die Spalte kommt über den bestehenden ALTER-TABLE-Mechanismus in `db.py`. Die
Antwort an die Seitenleiste ist ein Signal zum Schließen und zum Neuladen der Liste (D7).

**D7 – Listen aktualisieren.** Nach Speichern antwortet der Server wie bisher mit dem Fragment.
`app.js` lädt danach das `data-fragment` der Liste neu (Mechanismus des SSE-Refetch). Nach
dem Löschen setzt der Server `X-Lector-Panel: closed`. Das JS schließt daraufhin die Leiste,
nimmt das Dokument aus der Adresse und lädt die Liste neu. Ohne JS leitet der Server auf die
Liste weiter (`back`).

**D8 – Schreibrechte und Herkunft.** Alle Schreibzugriffe laufen über `PAPERLESS_TOKEN`. In
Paperless erscheint der Token-Nutzer als Urheber. Lector protokolliert jede Änderung und jedes
Löschen im Anwendungslog mit Paperless-ID, Feldnamen (ohne Inhalte) und dem angemeldeten
Nutzer (OIDC-Name, sonst „anonym“). Bei `AUTH_MODE=none` kann jeder im LAN schreiben. Das ist
heute beim Empfänger schon so und steht in `web-zugang.md`.

## Risks / Trade-offs

- [Token ohne Schreibrechte] → Paperless antwortet 403. Lector zeigt „Lectors Paperless-Zugang
  darf das nicht“. Die Rollout-Aufgabe prüft die Rechte vorab.
- [Paperless-Version: `created` als Datum vs. Datum mit Uhrzeit] → nur `YYYY-MM-DD` senden. Das
  akzeptieren beide Varianten. Rollout-Aufgabe prüft die Version auf dem NAS.
- [ASN-Dublette] → Paperless meldet 400 mit Feldfehler, Lector zeigt ihn am Feld.
- [Paralleler Schreiber zwischen Neulesen und PATCH] → sehr kleines Fenster, durch Diff auf
  geänderte Felder begrenzt; akzeptiert.
- [Neue Stammdaten ohne Zuordnung] → Paperless ordnet sie künftig nicht automatisch zu. Das ist
  gewollt (keine Klassifizierung durch Lector). Die Zuordnung pflegt man in Paperless.
- [Löschen eines Dokuments, das Lector exportiert hat] → Der SevDesk-Beleg bleibt bestehen. Die
  Rückfrage weist darauf hin, wenn die Rechnung exportiert ist.

## Migration Plan

Neue Spalte `documents.paperless_deleted_at` (nullable) per ALTER TABLE beim Start. Kein
Rückbau nötig, ältere Versionen ignorieren die Spalte. Rollout wie gewohnt: Merge baut das
Image, PullStack und DeployStack für `lector` in Komodo. Vorher prüfen, ob das Token
schreiben darf.

## Open Questions

Keine. Annahme: Notizen werden nur hinzugefügt und gelöscht, nicht bearbeitet. Paperless kennt
kein Bearbeiten von Notizen.
