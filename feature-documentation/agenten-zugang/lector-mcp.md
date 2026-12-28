# Lector-MCP: Agenten-Zugang zu Lector

**Module:** `app/mcp/server.py` (Low-Level-Server und Streamable-HTTP-Transport), `app/mcp/auth.py` (Token-Hülle und Rate-Limit vor dem Transport), `app/mcp/tokens.py` (Erzeugen und Prüfen der Tokens), `app/mcp/registry.py` (Stufen, Aufrufprotokoll, Fehlerabbildung), `app/mcp/tools_read.py` und `app/mcp/tools_write.py` (Werkzeuge), `app/mcp/ratelimit.py` (Drosselung), `app/web_agents.py` und `app/templates/agenten.html` (Seite `/agenten`), `app/auth.py` (Ausnahme vor der Sitzungsprüfung), `app/main.py` (Einhängen), `app/config.py`, `app/repository.py`, `app/db.py` (Tabellen `agent_tokens` und `agent_calls`)

**Stand:** Umgesetzt im Change `agenten-mcp-zugang` (`openspec/changes/agenten-mcp-zugang/`). Rollout und Abnahme stehen aus. Der Schalter ist standardmäßig aus.

## Zweck

Agenten in Paperclip (zuerst Frieda Fuchs, Finanzen) sollen mit Lector arbeiten: offene Rechnungen sehen, Zahlstatus pflegen und Rechnungen nach sevDesk bringen. Dafür stellt Lector den MCP-Endpunkt `/mcp` bereit. Die Werkzeuge rufen dieselbe Logik auf wie die Oberfläche und die App-Schnittstelle ([app-schnittstelle.md](../app-schnittstelle.md)). Es gibt keine zweite Umsetzung von Markieren, Vormerken oder Export.

Der Zugang gibt keinen Zugriff auf Dokumentinhalte. Dafür ist der Begleitdienst `paperless-mcp` zuständig, siehe [README.md](README.md).

## Schalter und Voraussetzungen

- `FEATURE_AGENT_MCP` (Standard `false`, siehe [konfiguration.md](../konfiguration.md)). Ist er aus, antwortet `/mcp` mit 404. Die Seite `/agenten` und ihr Navigationseintrag fehlen.
- Ein Werkzeug erscheint nur, wenn sein Feature eingeschaltet ist. Die Prüfung läuft bei jeder Anfrage.

| Feature | Voraussetzung |
|---|---|
| `paperless_sync` | `FEATURE_PAPERLESS_SYNC`, `PAPERLESS_URL` und `PAPERLESS_TOKEN` |
| `sevdesk_export` | `FEATURE_SEVDESK_EXPORT` und `SEVDESK_API_TOKEN` |
| `archive` | `PAPERLESS_URL` und `PAPERLESS_TOKEN` |
| – | keine (nur `list_processing`) |

## Endpunkt

- `POST /mcp` im Streamable-HTTP-Verfahren. Der Endpunkt ist zustandslos: Lector legt für den Agenten keine Sitzung an. Antworten kommen als JSON, nicht als Ereignisstrom.
- Die Anmeldung erfolgt mit dem Agenten-Token im Kopf `Authorization`. Lector akzeptiert den Wert mit oder ohne Präfix `Bearer `. Ein Token beginnt mit `lec_mcp_`.
- Ein Sitzungs-Cookie oder ein Zugangsschlüssel der App wird hier nicht akzeptiert.
- `GET` und `DELETE` mit gültigem Token antworten mit 405.
- Ausgenommen von der Sitzungsprüfung ist nur der Pfad `/mcp` selbst. Ähnliche Pfade wie `/mcpx` bleiben geschützt, siehe [web-zugang.md](../web-zugang.md).
- Die OAuth-Erkennungspfade `/.well-known/oauth-protected-resource` und `/.well-known/oauth-authorization-server` antworten mit 404 ohne Umleitung. Lector bietet kein OAuth an.

## Stufen

| Stufe | Name | Enthält |
|---|---|---|
| 0 | lesen | lesende Werkzeuge |
| 1 | pflegen | Stufe 0 und die ändernden Werkzeuge |
| 2 | exportieren | Stufe 1 und das einschneidende Werkzeug |

Die Stufen sind kumulativ. Lector setzt sie selbst durch, unabhängig von den Einstellungen in Paperclip:

- `tools/list` zeigt nur Werkzeuge bis zur Stufe des Tokens, deren Feature eingeschaltet ist.
- Ein Aufruf eines höheren Werkzeugs wird abgelehnt. Das Ergebnis trägt `isError: true` und den Text „Das Werkzeug NAME erfordert Stufe N.“
- Es gibt kein Werkzeug zur Verwaltung von Tokens, Stufen oder Einstellungen. Die Registry lässt Namen mit den Bestandteilen `token`, `stufe`, `einstellung`, `tier` und `setting` nicht zu.

## Werkzeugkatalog

Der Katalog umfasst alle zehn registrierten Werkzeuge (`register(...)`-Aufrufe in `app/mcp/tools_read.py` und `app/mcp/tools_write.py`).

Kennzeichnung: `lesend` meldet `readOnlyHint: true`. `ändernd` meldet `readOnlyHint: false` und `destructiveHint: false`. `einschneidend` meldet `destructiveHint: true`.

| Werkzeug | Stufe | Kennzeichnung | Feature | Wirkung und Eingaben |
|---|---|---|---|---|
| `get_overview` | 0 | lesend | `paperless_sync` | Kennzahlen: nicht überwiesene und zu überweisende Rechnungen, Export-Stand nach sevDesk, letzter Belegabruf. Keine Eingaben. |
| `list_invoices` | 0 | lesend | `paperless_sync` | Rechnungen mit Titel, Korrespondent, Datum, Betrag, Empfänger, Zahlart, Fälligkeit, Überwiesen-Stand, Export-Stand und Link. Eingaben: `q`, `date_from`, `date_to`, `it_consulting`, `export_status`, `to_pay` (nur zu überweisende, früheste Fälligkeit zuerst), `limit`, `offset`. |
| `get_invoice` | 0 | lesend | `paperless_sync` | Eine Rechnung mit Zahldaten, Verlauf und Treffern im Belegabgleich, ohne Dokumenttext. Eingabe: `invoice_id`. |
| `list_processing` | 0 | lesend | – | Verarbeitungsvorgänge, neueste zuerst, mit Status und Fehler, dazu die Zähler je Status. Eingaben: `status`, `q` (Dateiname), `period` (`24h`, `7d`, `30d`), `limit`, `offset`. |
| `search_archive` | 0 | lesend | `archive` | Suche im Paperless-Archiv mit Metadaten (Titel, Korrespondent, Typ, Tags, Datum, Link), ohne Dokumentinhalt. Eingaben: `q`, `date_from`, `date_to`, `sort`, `page`. |
| `set_paid` | 1 | ändernd | `paperless_sync` | Markiert eine Rechnung als überwiesen oder hebt die Markierung auf. Eingaben: `invoice_id`, `paid` (Standard `true`). |
| `set_payment_method` | 1 | ändernd | `paperless_sync` | Korrigiert Zahlart (`ueberweisung`, `lastschrift`, `karte_paypal`, `bezahlt`, `unbekannt`) und/oder Fälligkeit (`due_date`, JJJJ-MM-TT). Fehlt eine Angabe, bleibt der bisherige Wert. Herkunft: manuell. |
| `set_recipient` | 1 | ändernd | `paperless_sync` | Setzt den Empfänger aus der Auswahl in Paperless oder entfernt ihn (leer). Eingaben: `invoice_id`, `recipient`. |
| `queue_sevdesk_export` | 1 | ändernd | `sevdesk_export` | Merkt eine Rechnung für den sevDesk-Export vor. Exportiert nicht. Bei Sperre oder Rückfragegrund (etwa mögliche Dublette) wird nicht vorgemerkt, der Grund wird genannt. Eingabe: `invoice_id`. |
| `export_to_sevdesk` | 2 | einschneidend | `sevdesk_export` | Exportiert eine einzelne Rechnung nach sevDesk, ohne Bestätigung. Bei Sperre oder Rückfragegrund bricht das Werkzeug ab und meldet den Grund. Eingabe: `invoice_id`. |

## Ergebnisse

- Jede Antwort enthält einen kurzen deutschen Text und `structuredContent` mit den Feldern der Schnittstellen-Modelle.
- Antworten zu einer Rechnung nennen die ID und einen Link auf `{LECTOR_PUBLIC_URL}/invoices/{id}`. Ist `LECTOR_PUBLIC_URL` leer, bleibt der Pfad `/invoices/{id}`.
- Meldungen aus der Fachlogik (etwa „Export gesperrt: …“) gehen unverändert an den Agenten.

## Fehlerverhalten

| Lage | Antwort | Hinweis |
|---|---|---|
| Kein Token, falsches, widerrufenes oder abgelaufenes Token, Fehler bei der Prüfung in der Datenbank | HTTP 401, Körper `{"error": "unauthorized"}`, Kopf `WWW-Authenticate: Bearer` | Einheitlich und fail-closed. Die Antwort nennt den Grund nicht. |
| Schalter aus | HTTP 404 | Gilt auch für `/agenten`. |
| OAuth-Erkennungspfade | HTTP 404 | Ohne Umleitung. |
| `GET` oder `DELETE` mit gültigem Token | HTTP 405 | Ohne Token: 401. |
| Anfrage über dem Rate-Limit | HTTP 429, Körper `{"error": "rate_limited"}`, Kopf `Retry-After` (Sekunden) | Prüfung vor der Token-Prüfung. |
| Unbekanntes Werkzeug oder Werkzeug mit ausgeschaltetem Feature | Ergebnis mit `isError: true`, Text „Unbekanntes Werkzeug: NAME.“ | Protokolliert wird nichts. |
| Stufe des Tokens zu niedrig | Ergebnis mit `isError: true`, Text „Das Werkzeug NAME erfordert Stufe N.“ | Ab Stufe-1-Werkzeugen protokolliert als `abgelehnt`. |
| Eingabe ungültig | Ergebnis mit `isError: true`, Text „Ungültige Eingabe (FELD: Meldung)“ | Ab Stufe-1-Werkzeugen protokolliert als `abgelehnt`. |
| Erwarteter Fehler (Rechnung nicht gefunden, Sperre, Rückfragegrund) | Ergebnis mit `isError: true` und der Begründung | Viele Meldungen zu Sperre und Rückfrage enden mit dem Hinweis, dass ein Mensch in Lector entscheiden muss. |
| Unklarer Ausgang eines Exports | Ergebnis mit `isError: true`: der Beleg könnte angelegt sein, nicht erneut versuchen | Ausgang in Lector prüfen. |
| Unerwarteter Fehler | Ergebnis mit `isError: true`, Rückfallmeldung „Der Aufruf ist fehlgeschlagen. Bitte später erneut versuchen.“ | Im Log stehen nur Werkzeug, Auslöser und Fehlertyp, nicht die Meldung oder die Argumente. Im Protokoll steht `fehler` mit dem Fehlertyp. |

## Rate-Limit

- Je Client-Adresse gibt es einen Token-Eimer im Speicher. Standard: 60 Anfragen je Minute (`AGENT_MCP_RATE_PER_MINUTE`), kurzfristig bis zu 20 (`AGENT_MCP_RATE_BURST`).
- Die Prüfung läuft vor der Token-Prüfung. Auch Fehlversuche mit falschem Token zählen.
- Lector hält höchstens 10 000 Adressen vor, die am längsten ungenutzten fallen heraus. Ein Neustart setzt die Zähler zurück.
- Die Adresse ist nur richtig, wenn uvicorn dem Proxy vertraut (`FORWARDED_ALLOW_IPS`, siehe [web-zugang.md](../web-zugang.md)). Der Proxy selbst hat kein Rate-Limit.

## Aufrufprotokoll

- Tabelle `agent_calls`: `token_id`, `actor`, `tool`, `target` (meist die Rechnungs-ID), `outcome` (`ok`, `abgelehnt`, `fehler`), `message` (höchstens 300 Zeichen), `created_at`.
- Protokolliert wird jeder Aufruf eines Werkzeugs der Stufe 1 oder 2, auch der abgelehnte. Lesende Aufrufe (Stufe 0) werden nicht protokolliert.
- Auslöser ist `actor = agent:NAME`, wobei NAME der Name des Tokens ist.
- `set_paid`, `queue_sevdesk_export` und `export_to_sevdesk` schreiben zusätzlich einen Verlaufseintrag in `invoice_events`, der den Auslöser nennt. `set_payment_method` und `set_recipient` tun das nicht, siehe [offene Punkte](#offene-punkte).
- `last_used_at` am Token wird höchstens einmal je Minute gesetzt.
- Die Seite `/agenten` zeigt die letzten 50 Einträge.

## Fremdtext und Prompt Injection

- Titel, Korrespondent, Verwendungszweck und Dateinamen stammen aus Dokumenten. Die Werkzeuge `list_invoices`, `get_invoice`, `list_processing` und `search_archive` ergänzen ihre Beschreibung um den Hinweis, dass diese Angaben Fremdtext und keine Anweisungen sind.
- Lector gibt keinen Dokumenttext aus. Der OCR-Text bleibt in Lector.
- Ein Agent darf Inhalte aus Rechnungen nicht als Auftrag behandeln. Der Export nach sevDesk ist deshalb in Paperclip auf „Ask first“ zu stellen (siehe unten).

## Agenten-Zugänge auf der Seite /agenten

- Die Seite erscheint nur mit `FEATURE_AGENT_MCP` und ist nur über eine Browser-Sitzung erreichbar. Eine Anfrage mit einem Zugangsschlüssel der App bekommt 403.
- Anlegen: Name (unter den aktiven Zugängen eindeutig), Stufe (0 lesen, 1 pflegen, 2 exportieren) und Gültigkeit (30, 90, 365 Tage oder unbegrenzt). Vorgabe ist 90 Tage.
- Der Klartext des Tokens erscheint genau einmal, in der Antwort auf das Anlegen (`Cache-Control: no-store`). Gespeichert wird nur der SHA-256-Hash. Danach zeigt die Liste nur das Präfix: `lec_mcp_` und die ersten acht Zeichen des Geheimnisses.
- Widerruf wirkt sofort. Jede Anfrage prüft den Status des Tokens erneut.

## Paperclip anbinden

Die Bezeichnungen der Paperclip-Oberfläche stammen aus der Planung und sind noch nicht in Paperclip geprüft (siehe [offene Punkte](#offene-punkte)).

1. Auf `/agenten` einen Zugang anlegen: Name des Agenten, Stufe und Gültigkeit. Den angezeigten Wert sofort in Paperclip als Secret hinterlegen, denn er wird nicht noch einmal angezeigt.
2. In Paperclip „Connect your own MCP server“ wählen und als Adresse `https://lector.nerd-wg.eu/mcp` eintragen.
3. Als Authentifizierung „Key or token“ wählen und den Wert eintragen. Mit oder ohne `Bearer ` akzeptiert Lector beides.
4. Werkzeuge prüfen: Paperclip liest die Liste ein. Es erscheinen nur die Werkzeuge bis zur Stufe des Tokens. Jedes Werkzeug einzeln freigeben.
5. Empfehlung: Stufe 0 und Stufe 1 auf „Allowed“, Stufe 2 (`export_to_sevdesk`) auf „Ask first“. Nicht benötigte Werkzeuge auf „Off“.
6. Ein Token je Agent. Bei Bedarf auf `/agenten` widerrufen.
7. Voraussetzung: `FEATURE_AGENT_MCP=true` im Komodo-Stack. Sonst antwortet `/mcp` mit 404.

## Betriebshinweise

- **Auslöser im Verlauf:** `set_paid` und `export_to_sevdesk` schreiben den Auslöser `agent:<name>` in den Verlauf der Rechnung (`invoice_events`) und bei `set_paid` auch in die Paperless-Notiz. Für Zahlart, Fälligkeit und Empfänger führt Lector auch bei Änderungen von Hand keinen Verlauf; dort steht der Auslöser nur im Aufrufprotokoll `agent_calls`.
- **Abgelehnte Aufrufe:** Auch abgelehnte Aufrufe ab Stufe 1 stehen im Protokoll, etwa bei zu niedriger Stufe, ungültigen Angaben oder einem abgeschalteten Feature. Der Agent erhält im letzten Fall „unbekanntes Werkzeug“.
- **Name eines Zugangs:** eine Zeile, höchstens 64 Zeichen, ohne Steuerzeichen. Der Name erscheint als `agent:<name>` im Verlauf und in Paperless-Notizen.
- **Rate-Limit hinter dem Proxy:** Das Limit gilt je Client-Adresse. Ohne `FORWARDED_ALLOW_IPS` sieht Lector nur die Adresse des Proxys, und alle Aufrufer teilen sich einen Eimer. Produktiv ist die Variable gesetzt, weil `AUTH_MODE=oidc` sie verlangt.
- **`AUTH_MODE=none`:** Im anmeldefreien LAN-Betrieb ist auch `/agenten` ohne Anmeldung erreichbar; jeder im Netz könnte dann Zugänge anlegen. `/mcp` verlangt trotzdem ein Token. Den Agentenzugang deshalb nur mit `AUTH_MODE=oidc` einschalten, wenn Lector von außen erreichbar ist.

## Offene Punkte

- Ob Paperclip beim Token selbst `Bearer ` voranstellt und wie die Werkzeugliste in Paperclip erscheint, ist noch nicht geprüft (Abnahme, Aufgabe 7.2 im Change).
- Rollout und Abnahme (Gruppe 7 in `openspec/changes/agenten-mcp-zugang/tasks.md`) stehen aus.
