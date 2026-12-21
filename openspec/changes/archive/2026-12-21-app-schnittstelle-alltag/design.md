# Design

## Context

Die App-Schnittstelle (`app/api.py`, Router unter `/api/`) hat ein eigenes Fehlerformat
(`{"error": {"code", "message"}}`), eigene Ausgabemodelle (pydantic, Zeitangaben in UTC mit `Z`)
und nutzt die Sitzung über `Authorization: Bearer` (`app/auth.py`). Der Ereignisstrom `/events`
ist mit Bearer-Token nutzbar und sendet Token wie `doc:<id>`, `inv:<id>`, `rec:<id>`,
`batch:recipient`, `vouchers:sync`.

Die Fachlogik liegt schon in Schichten, die das Web nutzt:
- Archiv: `PaperlessSync.list_archive` (liefert `ArchivePage` mit Zeilen und Stammdatenlisten).
- Dokumentansicht: `PaperlessSync.load_document_view` (`DocumentView`).
- Pflege: `load_edit_view`, `save_metadata` (`MetadataForm`, `EditView`, `MetadataError`),
  `add_note`, `delete_note`, `delete_document`.
- Rechnungen: `invoice_overview.build_rows`/`apply_filters` (Übersicht), `save_giro_edits`,
  `set_paid`, `girocode.epc_payload`; der Aufbau der Übersicht steckt in
  `main._overview_context`.
- Empfänger: `list_recipient_documents`, `set_recipient`, `suggest_recipient`; Aufbau in
  `main._recipient_context`.
- Dateien: `fetch_document_preview` (Paperless-Vorschau), `main._locate_original_sync` (Original).

## Goals / Non-Goals

**Goals:**
- Alles, was die iOS-App für den Alltag braucht (Archiv, Ansicht, Datei, Pflege, Rechnungen mit
  GiroCode und „überwiesen“, Empfänger), über `/api/v1` mit JSON.
- Dieselbe Fachlogik wie im Web, keine zweite Implementierung.
- Bestehende Endpunkte und die heutige App bleiben unverändert lauffähig.

**Non-Goals:**
- Stapel-Export, Verwerfen von Prüffällen, KI-Stapellauf (bleiben im Web).
- Die iOS-App selbst (`ios-alltag`).
- Eine öffentliche oder versionierte Schnittstelle für Dritte. Die Schnittstelle bleibt die der
  eigenen App; `api_version` in `/api/info` bleibt 1, neue Endpunkte sind additiv.

## Decisions

**D1 – Aufteilung in Module.** `app/api.py` behält Basis, Fehlerformat, Anmeldung und Vorgänge.
Neue Endpunkte kommen in `app/api_paperless.py` (Funktionsauskunft, Archiv, Stammdaten,
Dokumentansicht, Datei, Pflege, Empfänger) und `app/api_invoices.py` (Rechnungen). Beide nutzen
`ApiError` und `UtcTime` aus `api.py` und werden in `main.py` wie `api_router` eingehängt.
Verworfen: alles in `api.py`, das Modul hätte dann weit über 1500 Zeilen.

**D2 – Gemeinsame Kontextaufbauten auslagern.** `_overview_context` (Rechnungen) und
`_recipient_context` (Empfänger) wandern als reine Funktionen ohne `Request` in
`app/invoice_overview.py` bzw. eine neue Funktion in `paperless_sync.py`; Web und Schnittstelle
rufen sie auf. Das Web rendert daraus HTML, die Schnittstelle JSON. So bleiben Filter und
Sortierung in beiden gleich (Spec-Anforderung).

**D3 – Funktionsauskunft `GET /api/v1/features`.** Antwort:
`{"archive": bool, "invoices": bool, "recipients": bool, "recipient_suggestions": bool,
"sevdesk": bool}` aus `sync.view_enabled`, `sync.enabled`, `sync.recipient_enabled`,
`sync.recipient_llm_enabled`, `sync.sevdesk_enabled`. Endpunkte eines abgeschalteten Bereichs
antworten mit 404 und Fehlercode `feature_disabled` (eine gemeinsame Abhängigkeit je Bereich).

**D4 – Endpunkte.**

| Methode und Pfad | Zweck |
|---|---|
| `GET /api/v1/features` | Bereiche (D3) |
| `GET /api/v1/archive` | Archiv: `q`, `correspondent`, `document_type`, `tag` (mehrfach), `from`, `to`, `sort`, `page` |
| `GET /api/v1/masterdata` | Korrespondenten, Dokumenttypen, Tags (`[{id, name}]`) |
| `GET /api/v1/paperless/{id}` | Dokumentansicht inkl. `modified`, Notizen mit `id`, Empfänger, `invoice_id` |
| `GET /api/v1/paperless/{id}/file` | Vorschau-PDF/-Bild |
| `GET /api/v1/documents/{id}/original` | Original eines Lector-Vorgangs |
| `PATCH /api/v1/paperless/{id}` | Metadaten (D5) |
| `POST /api/v1/paperless/{id}/notes` | Notiz anlegen `{text}` |
| `DELETE /api/v1/paperless/{id}/notes/{note_id}` | Notiz löschen |
| `DELETE /api/v1/paperless/{id}` | In den Papierkorb |
| `PUT /api/v1/paperless/{id}/recipient` | Empfänger `{recipient: str|null}` |
| `POST /api/v1/paperless/{id}/recipient/suggestion` | KI-Vorschlag anfordern |
| `GET /api/v1/recipients` | Empfänger-Liste: `q`, `missing`, `page` |
| `GET /api/v1/invoices` | Rechnungen: `q`, `open`, `sort`, `dir` |
| `GET /api/v1/invoices/{id}` | Rechnungsdetail inkl. `epc_payload` |
| `PUT /api/v1/invoices/{id}/payment` | Zahldaten korrigieren |
| `PUT /api/v1/invoices/{id}/paid` | `{paid: bool}` |
| `POST /api/v1/invoices/{id}/export` | SevDesk-Export `{confirm: bool}` (D10) |
| `PUT /api/v1/invoices/{id}/matches/{voucher_id}` | Belegabgleich `{decision: "confirm"|"reject"}` (D10) |
| `GET /api/v1/sevdesk/status` | Stand des Belegabzugs |
| `POST /api/v1/sevdesk/refresh` | Belegabzug anstoßen |

Löschen und Notiz-Löschen brauchen keine Rückfrage in der Schnittstelle; die App fragt selbst.

**D5 – Metadaten per PATCH.** Körper:
`{"modified": str, "orig": {...}, "changes": {...}, "confirm_new": bool}`. `orig` und
`changes` haben die Felder von `MetadataForm` (`title`, `created`, `correspondent`,
`document_type`, `tag_ids`, `new_tags` als Liste von Namen, `asn` als Zahl oder null).
Fehlt ein Feld in `changes`, gilt es als unverändert (aus `orig` übernommen). Die Route baut
daraus `MetadataForm`s und ruft `save_metadata`. `MetadataError` wird zu:
- 409 `conflict` mit `{current: <Dokumentansicht>, conflict: {feld: wert}, form: {...}}`
- 422 `needs_confirmation` mit `{new_names: [...]}`, 422 `invalid` mit `{fields: {feld: msg}}`
- 403 `paperless_forbidden`.
Das Fehlerformat bekommt dafür ein optionales `details`-Objekt neben `code` und `message`;
bestehende Fehler bleiben unverändert.

**D6 – Rechnungen.** Ausgabemodell aus `InvoiceRow` bzw. `PaperlessInvoice`. `epc_payload` nur,
wenn `valid_iban(iban)` und `amount` gesetzt sind, sonst `null`. `PUT …/payment` nimmt JSON
mit `amount` als Zahl und ruft `save_giro_edits`; Antwort ist das neue Detail. Der Filter
`open=true` entspricht „nicht überwiesen“.

**D10 – SevDesk über die Schnittstelle.** Liste und Detail liefern aus `InvoiceRow` zusätzlich
`context` (Einstufung: `bucket`, Begründung), `match` (Abgleichstand), `blockers`
(`hard`, `reasons`) und im Detail `candidates` aus `candidates_of` (Beleg-Kennung, Datum,
Lieferant, Betrag, Score, SevDesk-Link). `POST …/export` ruft `sync.export_invoice(id,
confirmed=confirm)` und antwortet immer mit 200 und `{outcome: {status, message, reasons,
voucher_id}, invoice: <Detail>}`; der Ausgang ist kein Fehler der Schnittstelle, die App
reagiert auf `status` (bei `needs_confirmation` fragt sie nach und sendet erneut mit
`confirm: true`). Nur eine unbekannte Rechnung ergibt 404. Die Logik der Web-Route
`invoice_match_decision` (Prüfung auf offenen ähnlichen Treffer, Ereignisse, unklaren Export
auflösen, Neuberechnung) wandert in eine Funktion `decide_voucher_match` in
`paperless_sync.py`, die Web und Schnittstelle nutzen; Ergebnis `decided`, `already` oder
`not_open` (→ 404 `match_not_open`). `sevdesk/refresh` ruft `sync.sync_vouchers()` und
liefert danach den Stand aus `repo.get_sevdesk_sync_state()`. Alle Endpunkte hängen am Bereich
`sevdesk` (D3).

**D7 – Dateien.** Beide Datei-Endpunkte nutzen die vorhandene Schutzlogik
(`_PREVIEW_TYPE_RE`, Endungs-Whitelist, `nosniff`, `Cache-Control: private, no-store`) und
setzen `Content-Disposition: inline; filename*=…`. Fehler kommen im JSON-Format der
Schnittstelle (`not_found`, `original_missing`, `unsupported_type`). Die Hilfsfunktionen aus
`main.py` wandern dafür in ein Modul (`app/dateiauslieferung.py`), damit `api_paperless` nicht
`main` importiert.

**D8 – Ereignis `pl:<paperless_id>`.** Neues Token aus `Repository.notify_paperless(id)`;
`save_metadata`, `add_note`, `delete_note` und `delete_document` rufen es nach Erfolg auf.
Empfänger-Änderungen senden weiter `rec:<id>` (schon vorhanden, gilt laut Spec ebenfalls als
Paperless-Ereignis). Die Weboberfläche lädt bei jedem Token neu und braucht keine Änderung.

**D9 – Paperless nicht erreichbar.** `httpx.HTTPError` unter `/api/` wird zu 502
`paperless_unavailable` im JSON-Format statt der HTML-Antwort des Web-Handlers.

## Risks / Trade-offs

- [Archiv ruft Paperless bei jedem Abruf] → wie im Web; die App sollte nur bei Bedarf und nicht
  bei jedem Ereignis neu laden. Hinweis in der Doku.
- [Auslagern von `_overview_context`/`_recipient_context` verändert Web-Code] → Bestandstests
  des Webs müssen unverändert grün bleiben; reine Verschiebung ohne Verhaltensänderung.
- [Export aus der App ohne Sichtprüfung des Belegs] → dieselben Sperren und Rückfragen wie im
  Web; die App zeigt Gründe und Kandidaten vor dem Bestätigen (Aufgabe von `ios-alltag`).
- [EPC-Text enthält Zahldaten] → nur für angemeldete Clients, wie die GiroCode-Grafik im Web.
- [PATCH-Körper anders als das Web-Formular] → beide münden in `MetadataForm`; Tests prüfen
  die Abbildung.

## Migration Plan

Additiv: keine Datenbankänderung, keine neue Konfiguration. Rollout wie üblich (Merge, Image,
Komodo). Die heutige App nutzt nur alte Endpunkte und läuft weiter. Prüfung nach dem Rollout mit
`curl` und Bearer-Token aus einer App-Sitzung ist nicht möglich, ohne das Token zu zeigen;
deshalb Abnahme über Tests und eine Stichprobe im Container mit einer frischen Sitzung.

## Open Questions

Keine. SevDesk-Export und Belegabgleich sind auf Wunsch (2026-12-21) Teil des Changes;
Stapel-Export und Verwerfen von Prüffällen bleiben vorerst im Web.
