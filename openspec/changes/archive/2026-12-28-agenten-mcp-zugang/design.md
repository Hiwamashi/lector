# Design

## Context

Motivation und Umfang: siehe proposal.md. Vorbild ist der Change `agent-mcp-zugang` des Renovate-Dashboards, angepasst an Lector (Python, FastAPI, SQLite, ein Prozess).

Ausgangslage im Code:

- `app/auth.py`: `AuthMiddleware` prüft jede Anfrage. Offene Pfade stehen in `_OPEN_PATHS`/`_OPEN_PREFIXES`. Eine Anfrage mit `Authorization: Bearer` geht in die Weiche für den Zugangsschlüssel der App (`load_app_session`, signierte `sid` aus `web_sessions`). Ohne Sitzung antworten Pfade ohne `text/html` mit 401, Seiten leiten auf `/login` um.
- Rechnungslogik liegt in `PaperlessSync` (`app/paperless_sync.py`): `set_paid`, `set_recipient`, `save_giro_edits`, `export_invoice` mit `export_blockers`, Vormerken (Status `queued`). Die App-Schnittstelle (`app/api_invoices.py`, `app/api_paperless.py`) ruft dieselben Methoden. Die Ausgabe-Modelle dort (`InvoiceOut`, Detail) sind ein guter Ausgangspunkt für Werkzeugergebnisse.
- Verlauf: `invoice_events` hält Ereignisse je Rechnung, `correspondent_merges` hat eine Spalte `user`. Einen allgemeinen Auslöser gibt es nicht.
- Proxy: `lector.nerd-wg.eu` hängt hinter einem TLS-Proxy auf dem NAS; ein Rate-Limit dort ist nicht vorhanden. `FORWARDED_ALLOW_IPS` ist gesetzt, `request.client.host` ist also die echte Adresse.
- Paperclip bindet Remote-MCP über „Connect your own MCP server“ an, mit „Key or token“ im `Authorization`-Header, und sucht vorher OAuth-Metadaten (RFC 9728).

## Goals / Non-Goals

**Goals:**
- Ein Endpunkt, der nur vorhandene Logik aufruft; keine zweite Umsetzung von Markieren, Vormerken oder Export.
- Fail-closed an jeder Stelle; außerhalb von `/mcp` ändert sich für Menschen und App nichts.
- Stufen setzt Lector durch, unabhängig von der Einstellung in Paperclip.

**Non-Goals:**
- Sitzungen, Server-Sent Events oder Benachrichtigungen an den Agenten.
- Zugriff auf Dokumentinhalte (dafür `paperless-mcp`).
- Ein eigener Container für MCP.

## Decisions

### D1 – MCP im Lector-Prozess
`/mcp` ist eine ASGI-Unteranwendung im selben Prozess, eingehängt in `app/main.py`. Sie nutzt dieselbe `Repository`- und `PaperlessSync`-Instanz wie Oberfläche und Schnittstelle.
*Alternative:* eigener Dienst, der Lectors `/api/v1` aufruft. Verworfen: Er bräuchte eine Maschinenanmeldung an der App-Schnittstelle, also eine zweite Vertrauensgrenze, und doppelte Konfiguration.

### D2 – Streamable HTTP, zustandslos, nur JSON
Offizielles Python-SDK `mcp` (gepinnt), Low-Level-`Server` mit eigenen Handlern für `tools/list` und `tools/call`, Transport `StreamableHTTPSessionManager(stateless=True, json_response=True)`. Nur `POST /mcp`; `GET` und `DELETE` antworten 405. Die Low-Level-Schnittstelle ist nötig, um die Liste nach Stufe zu filtern und zu hohe Aufrufe mit der nötigen Stufe zu beantworten. Eingabeschemata als Pydantic-Modelle, ausgegeben als JSON-Schema. Aufgabe 1.1 bestätigt, dass die gepinnte Version beides bietet und mit der vorhandenen `anyio`-/`starlette`-Version läuft.
*Alternativen:* `FastMCP` mit Dekoratoren (filtert die Liste nicht je Anfrage); eigenes JSON-RPC (Protokollversionen, Konformität).

### D3 – Ausnahme in der Middleware, Prüfung am Endpunkt
`AuthMiddleware` erhält vor der Bearer-Weiche eine Ausnahme: exakter Pfad `/mcp` sowie die Präfixe `/.well-known/oauth-protected-resource` und `/.well-known/oauth-authorization-server`. Für sie gibt es keine Sitzung (`scope["session"] = {}`), keine Herkunftsprüfung und kein Cookie. Die Erkennungspfade beantwortet eine eigene Route mit 404. Die Token-Prüfung macht eine schmale ASGI-Hülle vor dem MCP-Transport (`app/mcp/auth.py`): ohne gültiges Token 401 mit `WWW-Authenticate: Bearer`, sonst steht der Token-Datensatz im `scope`. Bei `AUTH_MODE=none` ist die Middleware durchlässig; die Hülle prüft trotzdem.
Agenten-Tokens tragen ein eigenes Präfix und werden von `load_app_session` nie angenommen, umgekehrt nimmt die Hülle keine App-Schlüssel an.

### D4 – Token-Format und Speicherung
Wert `lec_mcp_` + 32 Zufallsbytes (base64url, `secrets.token_urlsafe(32)`). Gespeichert: SHA-256 (hex) des ganzen Werts, eindeutig, und die ersten 8 Zeichen nach dem Präfix. Prüfung per Lookup über den Hash. Header mit und ohne `Bearer `.
Tabelle `agent_tokens`: `id`, `name`, `tier` (0–2, CHECK), `token_hash` (UNIQUE), `token_prefix`, `created_by`, `created_at`, `expires_at` (NULL = unbegrenzt), `revoked_at`, `revoked_by`, `last_used_at`. Eindeutiger Name unter aktiven Tokens: Prüfung und Einfügen in einer Transaktion mit `BEGIN IMMEDIATE` (SQLite sperrt damit Schreiber). Letzte Nutzung: `UPDATE … WHERE last_used_at IS NULL OR last_used_at < ?` mit „jetzt minus 60 s“.

### D5 – Werkzeugkatalog

| Stufe | Werkzeug | Grundlage | Kennzeichnung |
|---|---|---|---|
| 0 | `get_overview` | Zähler aus `Repository`, letzter Sync | lesend |
| 0 | `list_invoices` | `Repository.list_invoices` mit Filtern wie `/api/v1/invoices` | lesend |
| 0 | `get_invoice` | Rechnungsdetail wie die Schnittstelle, ohne OCR-Text | lesend |
| 0 | `list_processing` | Vorgangsliste wie `/api/v1/documents` | lesend |
| 0 | `search_archive` | Archivsuche wie `/api/v1/archive` (Metadaten) | lesend |
| 1 | `set_paid` | `PaperlessSync.set_paid` | ändernd |
| 1 | `set_payment_method` | aus `zahlart-erkennen` | ändernd |
| 1 | `set_recipient` | `PaperlessSync.set_recipient` | ändernd |
| 1 | `queue_sevdesk_export` | Vormerken wie in der Übersicht | ändernd |
| 2 | `export_to_sevdesk` | `PaperlessSync.export_invoice(confirmed=False)` | einschneidend |

`export_to_sevdesk` ruft den Export immer ohne Bestätigung auf. Liefert die Prüfung Rückfragegründe, bricht das Werkzeug ab und meldet sie. Werkzeuge der Archiv- und Rechnungsfunktionen stehen nur in der Liste, wenn das jeweilige Feature an ist (`FEATURE_PAPERLESS_SYNC`, sevDesk-Export).
Kennzeichnung über MCP-Annotationen: lesend `readOnlyHint: true`; ändernd `readOnlyHint: false, destructiveHint: false`; einschneidend `destructiveHint: true`.
Ergebnisse: kurzer deutscher Text plus `structuredContent` (die Felder der Schnittstellen-Modelle). Fehler als Ergebnis mit `isError: true`; unerwartete Fehler ergeben eine feste Rückfallmeldung, im Log nur Werkzeug, Auslöser und Fehlertyp.

### D6 – Auslöser und Protokoll
`actor = "agent:" + token.name`. Neue Tabelle `agent_calls` (`token_id`, `actor`, `tool`, `target`, `outcome` `ok|abgelehnt|fehler`, `message`, `created_at`) für jeden Aufruf eines ändernden oder einschneidenden Werkzeugs, auch abgelehnte. Zusätzlich schreiben die Werkzeuge ein Ereignis in `invoice_events` mit dem Auslöser im Text, wo die Aktion heute schon ein Ereignis erzeugt. Die Methoden in `PaperlessSync` erhalten dafür einen optionalen Parameter `actor`. Lesende Aufrufe werden nicht protokolliert, nur `last_used_at`.

### D7 – Rate-Limit in Lector
Da der Proxy kein Rate-Limit hat, begrenzt Lector selbst: Token-Bucket je Client-Adresse im Speicher, Startwert 60 Anfragen je Minute, Burst 20 (`AGENT_MCP_RATE_PER_MINUTE`, `AGENT_MCP_RATE_BURST`). Die Prüfung läuft vor der Token-Prüfung, damit Raten von Tokens ebenfalls gebremst wird. Höchstens 10 000 Einträge, älteste werden verdrängt. Ein Neustart setzt die Zähler zurück; das ist für einen Einzelprozess vertretbar.

### D8 – Seite „Agenten-Zugänge“
Route `/agenten`, Navigationseintrag nur bei eingeschaltetem Feature. Anlegen und Widerrufen sind Formular-POSTs mit Herkunftsprüfung und Rückfrage nach dem vorhandenen Muster (`data-confirm`). Nur eine Browser-Sitzung darf die Seite öffnen; Anfragen mit Zugangsschlüssel der App bekommen 403. Den Klartext gibt nur die Antwort auf das Anlegen aus (Seite mit einmaliger Anzeige, `Cache-Control: no-store`); er wird nicht gespeichert und nicht protokolliert. Darunter die letzten 50 Einträge aus `agent_calls`. Gestaltung nach `DESIGN.md`.

### D9 – Konfiguration
`FEATURE_AGENT_MCP` (Standard `false`), Rate-Limit-Werte (D7). Keine weiteren Geheimnisse: Die Tokens liegen nur gehasht in der Datenbank.

## Risks / Trade-offs

- [Öffentlicher Pfad, nur durch das Token geschützt] → 256 Bit Zufall, Hash-Speicherung, Rate-Limit, Stufen, Widerruf mit sofortiger Wirkung, Vorgabe 90 Tage; „unbegrenzt“ nur mit ausdrücklichem Hinweis.
- [Geleaktes Token der Stufe 2 exportiert nach sevDesk] → nur Einzel-Export, nur ohne Rückfragegründe, Dublettenprüfung greift; Empfehlung „Ask first“ in Paperclip; Export lässt sich in sevDesk rückgängig machen.
- [Prompt Injection über Rechnungstexte] → kein Dokumenttext in Ergebnissen; Titel und Verwendungszweck bleiben Fremdtext, die Werkzeugbeschreibungen sagen das. Die Grenze liegt in den Stufen, nicht im Verhalten des Agenten.
- [Neue Abhängigkeit `mcp` mit eigenem `starlette`/`anyio`-Bedarf] → gepinnt, Aufgabe 1.1 prüft Verträglichkeit, Renovate pflegt sie.
- [SSE-Verbindungen und lange Exporte im selben Prozess] → zustandslos ohne Stream; der Export ist ein einzelner Aufruf wie in der Oberfläche.
- [Paperclip deutet die 404 der OAuth-Erkennung anders] → Abnahme (Aufgabe 7.2).

## Migration Plan

1. Merge; Rollout über Komodo nur mit Freigabe. Die Migration legt `agent_tokens` und `agent_calls` an (rein additiv).
2. Mit `FEATURE_AGENT_MCP=false` ändert sich nichts. Einschalten im Komodo-Stack, dann antwortet `/mcp` ohne Token mit 401.
3. Abnahme mit einem Token der Stufe 0, danach das Token für Frieda (Stufe 1).
4. Rückweg: Tokens widerrufen (sofort) oder Schalter aus; die Tabellen können bleiben.

## Open Questions

- Rate-Limit-Werte: Startwert 60/min, Burst 20; nach den ersten Wochen anhand der Logs nachstellen.
