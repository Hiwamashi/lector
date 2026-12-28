# Tasks

Tests gezielt mit `uv run pytest -q -p no:cacheprovider <pfad>`, die ganze Suite am Ende einer Gruppe.

## 1. Grundlagen

- [x] 1.1 Paket `mcp` gepinnt aufnehmen (`uv add`), Verträglichkeit mit `fastapi`/`starlette`/`anyio` prüfen; minimaler Test, der einen zustandslosen Low-Level-Server mit `json_response` startet und `initialize` beantwortet
- [x] 1.2 Tabellen `agent_tokens` und `agent_calls` per Migration (D4, D6); Prüfung: Migrationstest auf bestehender Datenbank, CHECK auf `tier` 0–2 greift
- [x] 1.3 `app/mcp/tokens.py`: Erzeugen (Format, Hash, Präfix), Prüfen (mit/ohne `Bearer`, unbekannt, widerrufen, abgelaufen, unbegrenzt), `last_used_at` höchstens je Minute; Unit-Tests für alle Fälle und ein Test, dass kein Token-Wert in Logs oder Meldungen auftaucht
- [x] 1.4 Einstellungen `FEATURE_AGENT_MCP`, `AGENT_MCP_RATE_PER_MINUTE`, `AGENT_MCP_RATE_BURST` in `app/config.py` und `.env.example`; Prüfung: `tests/test_config.py`

## 2. Zugangsweg

- [x] 2.1 `AuthMiddleware`: Ausnahme für exakt `/mcp` und die beiden OAuth-Präfixe vor der Bearer-Weiche, ohne Sitzung und ohne Herkunftsprüfung; Route für die Erkennungspfade mit 404. Tests: `/mcp` ohne Sitzung erreicht die Hülle, `/mcpx` und `/invoices` bleiben geschützt, Agenten-Token an `/api/v1/invoices` ergibt 401
- [x] 2.2 `app/mcp/auth.py` und Einhängen in `app/main.py`: Rate-Limit zuerst (D7), dann Token-Prüfung (401 mit `WWW-Authenticate: Bearer`, einheitlich, auch bei Datenbankfehler), `GET`/`DELETE` 405, Schalter aus 404. Tests: ohne Token, falsches, widerrufenes, abgelaufenes Token, Cookie bzw. App-Schlüssel statt Token, gültiges Token mit `initialize`, 429 über der Grenze, `AUTH_MODE=none`

## 3. Werkzeuge

- [x] 3.1 `app/mcp/registry.py`: Werkzeuge mit Stufe, Annotationen und Pydantic-Schema; `tools/list` nach Stufe und Feature gefiltert, `tools/call` über der Stufe mit Meldung zur nötigen Stufe; Fehlerabbildung. Tests: Liste je Stufe 0–2, Aufruf über der Stufe, unbekanntes Werkzeug, kein Token-Werkzeug in irgendeiner Liste
- [x] 3.2 Werkzeuge der Stufe 0 (D5) über die vorhandenen Abfragen und Ausgabe-Modelle der Schnittstelle. Tests: Filter „zu überweisen“ mit Sortierung, Rechnungsdetail ohne OCR-Text, lesende Aufrufe schreiben nichts in `agent_calls`
- [x] 3.3 Werkzeuge der Stufe 1 mit `actor` in `PaperlessSync` (D6). Tests je Werkzeug: Wirkung wie in der Oberfläche, Eintrag in `agent_calls` und `invoice_events` mit `agent:<name>`, unbekannte Rechnung abgelehnt ohne Paperless-Aufruf, Vormerken exportiert nicht
- [x] 3.4 `export_to_sevdesk` (Stufe 2): ohne Bestätigung, Abbruch bei Sperre oder Rückfragegrund. Tests mit Fake-sevDesk: Export ohne Gründe, Abbruch bei möglicher Dublette mit Meldung, Protokoll auch bei Ablehnung

## 4. Agenten-Zugänge in der Oberfläche

- [x] 4.1 Seite `/agenten` mit Navigationseintrag (nur bei eingeschaltetem Feature): Liste, Anlegen (Name, Stufe, 30/90/365/unbegrenzt, Vorgabe 90), einmalige Anzeige, Widerruf, letzte 50 Aufrufe; nur Browser-Sitzung. Web-Tests: Anlegen zeigt den Wert genau einmal, Neuladen nur das Präfix, Name vergeben, Hinweis bei „unbegrenzt“, Widerruf, App-Schlüssel bekommt 403
- [x] 4.2 Sichtprüfung bei 1440 und 390 px, hell und dunkel; Prüfung: Screenshots ohne Befund

## 5. Doku

- [x] 5.1 `feature-documentation/agenten-zugang/lector-mcp.md` neu: Endpunkt, Stufen, Werkzeugkatalog mit Kennzeichnung, Fehlerverhalten, Rate-Limit, Seite der Agenten-Zugänge; Abgrenzung zu `paperless-mcp` im `README.md` des Ordners; prüfen, dass jedes Werkzeug der Registry darin steht
- [x] 5.2 `web-zugang.md`, `konfiguration.md`, `PRODUCT.md`, `CLAUDE.md` (Agentenzugang als weitere Anbindung), `prd/PROGRESS.md` nachziehen
- [x] 5.3 Abschnitt „Paperclip anbinden“: Token anlegen, „Connect your own MCP server“ mit `https://lector.nerd-wg.eu/mcp`, „Key or token“, Werkzeuge prüfen und freigeben, empfohlene Einstellung (Stufe 0 und 1 Allowed, Stufe 2 Ask first), ein Token je Agent

## 6. Abschluss

- [x] 6.1 Ganze Testsuite und ruff; Prüfung: alles grün

## 7. Abnahme (nach Merge und freigegebenem Rollout)

- [ ] 7.1 (teilweise, 2026-12-28: alles außer `/invoices` mit echtem Agenten-Token bestanden; Rest in `prd/PROGRESS.md`) Negativproben von außen: `/mcp` ohne Token 401, `/.well-known/oauth-protected-resource/mcp` 404 ohne Umleitung, `/invoices` mit Agenten-Token ohne Sitzung leitet zur Anmeldung, Rate-Limit liefert 429
- [ ] 7.2 Token der Stufe 0 anlegen und in Paperclip verbinden: Paperclip bietet „Key or token“ an, liest die Werkzeuge ein und stuft sie wie gekennzeichnet ein; `list_invoices` liefert Daten. Festhalten, ob Paperclip `Bearer ` voranstellt
- [ ] 7.3 Token der Stufe 1 für Frieda: eine Testrechnung als überwiesen markieren und zurücknehmen, Einträge mit `agent:<name>` prüfen; ein Testtoken widerrufen und prüfen, dass die nächste Anfrage 401 ergibt

## Workflow follow-up

- `zahlart-erkennen` vor diesem Change umsetzen (Werkzeug `set_payment_method`, Filter „zu überweisen“).
- Archiviert am 2026-12-28 vor der Abnahme (Entscheidung des Nutzers, Paperclip noch nicht bereit); 7.1 bis 7.3 werden in `prd/PROGRESS.md` weitergeführt.
- Dem Plattform-Agenten melden, dass Frieda über `https://lector.nerd-wg.eu/mcp` angebunden werden kann; in `kit-paperclip` Verbindung und Agent nachziehen.
