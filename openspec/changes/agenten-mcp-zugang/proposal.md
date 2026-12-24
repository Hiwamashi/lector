# Proposal

## Why

Agenten in Paperclip (`https://paperclip.krinke-it.cloud`), zuerst Frieda Fuchs (Finanzen), sollen mit Lector arbeiten: offene Rechnungen sehen, Zahlstatus pflegen und Rechnungen nach sevDesk bringen. Paperless erreichen Agenten schon über den Begleitdienst `paperless-mcp` (Spec `agenten-zugang`). Was nur Lector kennt, also Rechnungsstatus, GiroCode-Daten, sevDesk-Export und Belegabgleich, Empfänger und Verarbeitung, ist für sie unerreichbar: Lector kennt nur Menschen mit Plattform-Anmeldung (Browser-Sitzung oder Zugangsschlüssel der App). Paperclip bindet eigene Remote-MCP-Server mit einem Token im `Authorization`-Header an und regelt jedes Werkzeug einzeln (Allowed, Ask first, Off). Ein MCP-Endpunkt in Lector macht die vorhandene, geprüfte Logik für Agenten nutzbar, ohne sie zu umgehen.

## What Changes

- **MCP-Endpunkt** `/mcp` in Lector (Streamable HTTP, zustandslos, nur JSON). Werkzeuge in drei Stufen, jede schließt die darunterliegenden ein:
  - Stufe 0 *lesen*: Übersicht, Rechnungen mit Filtern (auch „zu überweisen“), Rechnungsdetail mit Zahldaten, Export-Stand und Abgleich, Verarbeitungsvorgänge, Archivsuche nach Metadaten
  - Stufe 1 *pflegen*: als überwiesen markieren oder aufheben, Zahlart und Fälligkeit korrigieren, Empfänger setzen, zum sevDesk-Export vormerken
  - Stufe 2 *exportieren*: eine Rechnung nach sevDesk exportieren, mit denselben Prüfungen wie in der Oberfläche
  Alle Werkzeuge nutzen dieselbe Logik wie Oberfläche und App-Schnittstelle. Ändernde Aufrufe stehen in einem Agenten-Protokoll mit `agent:<name>` als Auslöser.
- **Agenten-Zugänge** als neue Seite in Lector: Tokens mit Name, Stufe und Gültigkeit (30, 90 als Vorgabe, 365 Tage oder unbegrenzt) anlegen, Wert genau einmal sehen, widerrufen. Gespeichert wird nur ein Hash. Agenten können keine Tokens anlegen oder ändern.
- **Zugangsweg:** `/mcp` und die OAuth-Erkennungspfade unter `/.well-known/` sind von der Sitzungsprüfung ausgenommen. `/mcp` prüft stattdessen das Token, fail-closed. Die Erkennungspfade antworten mit 404. Ein Rate-Limit in Lector begrenzt Anfragen je Adresse.
- **Schalter** `FEATURE_AGENT_MCP` (Standard aus). Aus: `/mcp` antwortet 404, die Seite der Agenten-Zugänge fehlt.
- **Doku** zur Einrichtung in Paperclip (Verbindung, Token als Secret, empfohlene Einstellung je Werkzeug).

Nicht Teil dieses Changes:

- Zugriff auf Inhalt und Text von Dokumenten. Dafür gibt es `paperless-mcp`.
- Hochladen, Papierkorb, Metadaten-Pflege, Stammdaten zusammenführen, Freigeben oder Verwerfen angehaltener Vorgänge. Diese bleiben Menschen vorbehalten.
- OAuth, Token-Ausgabe per API, Tokens mit einzelnen Werkzeugen statt Stufen.
- Agenten, Projekte und Freigaben in Paperclip selbst.

## Capabilities

### New Capabilities

- `lector-agenten-zugang`: Maschinenzugang für Agenten zu Lector über MCP: Token-Modell und -Verwaltung, Stufen, Werkzeugkatalog, Prüfung, Rate-Limit und Protokoll von Agenten-Aufrufen.

### Modified Capabilities

- `web-zugang`: Die Sitzungsprüfung nimmt `/mcp` und die OAuth-Erkennungspfade aus; an `/mcp` gilt die Token-Prüfung des Agentenzugangs.

## Impact

- **Abhängigkeit:** Die Werkzeuge zu Zahlart und Fälligkeit und der Filter „zu überweisen“ setzen `zahlart-erkennen` voraus. Reihenfolge: `zahlart-erkennen` zuerst umsetzen.
- **Code:** `app/auth.py` (Ausnahme `/mcp` und `/.well-known/oauth-*`), neues Paket `app/mcp/` (Endpunkt, Token-Prüfung, Werkzeuge, Rate-Limit), `app/main.py` (Einhängen, Seite `/agenten`), `app/repository.py` und `app/db.py` (Tabellen `agent_tokens`, `agent_calls`), `app/config.py` (`FEATURE_AGENT_MCP`, Rate-Limit-Werte), Templates für die Seite.
- **Abhängigkeiten:** Python-Paket `mcp` (offizielles SDK), gepinnt, von Renovate gepflegt.
- **Deployment:** keine Änderung am Proxy; `lector.nerd-wg.eu/mcp` ist über den vorhandenen Weg erreichbar. Neue Variable `FEATURE_AGENT_MCP` im Komodo-Stack. Rollout nur mit Freigabe.
- **Sicherheit:** ein zusätzlicher öffentlicher Pfad, geschützt allein durch das Token. Ein Token der Stufe 2 kann nach sevDesk exportieren; deshalb Vorgabe 90 Tage, Widerruf mit sofortiger Wirkung und die Empfehlung, Stufe-2-Werkzeuge in Paperclip auf „Ask first“ zu stellen. Werkzeugergebnisse enthalten Texte aus Rechnungen (Titel, Korrespondent, Verwendungszweck). Das ist Fremdtext, und die Doku weist darauf hin.
- **Paperclip:** Verbindung „Connect your own MCP server“ mit `https://lector.nerd-wg.eu/mcp` und „Key or token“.
