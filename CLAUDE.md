# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projektstatus

Das MVP ist vollständig umgesetzt und läuft produktiv auf dem NAS. Dazu kommen zwei
Zusatz-Features: die Paperless-Integration (GiroCode, SevDesk-Export, Empfänger-Zuordnung,
standardmäßig über `FEATURE_PAPERLESS_SYNC` deaktiviert) und das Image-Deployment über die
Scaleway Container Registry. Der OCR-Weg ist mit echten Document-AI-Credentials verifiziert.
Neu im Einsatz ist eine native iOS-App (`ios/`, SwiftUI, XcodeGen, Verteilung per TestFlight)
samt JSON-Schnittstelle unter `/api/` (`app/api.py`); Stand und zurückgestellte Geräteabnahme
in `PROGRESS.md`.

**Maßgebliche Quellen:** `prd/PROGRESS.md` für den aktuellen Stand, `prd/PRD_Lector.md` für
die Soll-Architektur. Die unten beschriebene Architektur entspricht dem umgesetzten Code;
bewusste Abweichungen vom PRD sind in `PROGRESS.md` begründet (u. a. UI-Stack, keine lokale
Drehung der Seiten).

**Prämisse (2026-12-20):** Im Alltag nutzt man nur noch Lector; Paperless ist das Backend. Der Bereich Archiv
(lesende Suche über alle Paperless-Dokumente, Change `dokument-archiv`) ist im Einsatz. Das Bearbeiten von Metadaten ist mit `metadaten-pflege` im Einsatz; die Grenze steht in `PRODUCT.md`. Korrespondenten, Dokumenttypen und Tags lassen sich seit `stammdaten-zusammenfuehren` in Lector zusammenführen (im Einsatz); Umbenennen bleibt in Paperless, gelöscht wird nur als letzter Schritt eines Zusammenführens. Die JSON-Schnittstelle für die App deckt seit `app-schnittstelle-alltag` Archiv, Pflege, Rechnungen, SevDesk-Export, Belegabgleich und Empfänger ab; die iOS-App nutzt sie seit `ios-alltag` mit eigenen Reitern (Archiv, Rechnungen, Empfänger).

## Was ist Lector?

Lector ist ein lokaler Backend-Service (zusätzlicher Docker-Container im bestehenden Paperless-ngx-Compose-Stack). Er überwacht einen Eingangsordner, veredelt eingehende Dokumente (Bilder, PDF, TIFF) per Cloud-OCR (Google Document AI) zu durchsuchbaren „Sandwich"-PDFs und legt sie für den automatischen Import in Paperless-ngx ab. E-Rechnungen (XRechnung, ZUGFeRD/Factur-X) werden deterministisch erkannt und **unverändert** durchgereicht.

**Kernprinzip:** Lector schiebt sich als Veredelungsschritt **vor** Paperless, ersetzt es nicht. Lector ist die einzige Oberfläche im Alltag, Paperless das Backend. Der Veredelungskern kümmert sich um Texterkennung und Bildaufbereitung; Rechnungs- und Empfängerabläufe, die lesende Dokumentansicht und das lesende Archiv sind Zusätze darüber (Grenze siehe `PRODUCT.md`). Automatische Klassifizierung per Regel, Regeln und Berechtigungen bleiben bei Paperless; Tags, Korrespondenten, Dokumenttypen, Archivnummer und Notizen pflegt Lector seit `metadaten-pflege` selbst.

## Tech-Stack

- **Sprache/Runtime:** Python 3.12+
- **Web-Framework:** FastAPI + uvicorn (ein Prozess für Web-UI, interne API und Hintergrund-Worker)
- **UI:** serverseitige Jinja2-Templates + offline-CSS + Vanilla-JS (**kein** Node-Buildchain,
  **kein** HTMX/Tailwind zur Laufzeit — bewusste Abweichung vom PRD, siehe `PROGRESS.md`)
- **Live-Status:** Server-Sent Events (SSE)
- **Bildvorverarbeitung:** OpenCV + Pillow (Kontrast/Graustufen nur für die OCR-Eingabe; keine Drehung durch Lector, Orientierung übernimmt Document AI)
- **PDF-Handling:** pypdf / pikepdf (Split/Merge, eingebettete Dateien) + reportlab (Textlayer)
- **OCR-Engine:** google-cloud-documentai, hinter einem austauschbaren Adapter-Interface
- **Watch-Folder:** watchdog
- **Datenbank:** SQLite (WAL-Mode)
- **Deployment:** Docker, Service im bestehenden Paperless-Compose

## Architektur-Eckpunkte

- **Ein Container, ein Prozess:** FastAPI/uvicorn bedient Web-UI und interne API; ein asynchroner Hintergrund-Worker (asyncio-Task) überwacht den Watch-Folder und arbeitet die Queue **seriell** ab.
- **CPU vs. I/O:** CPU-lastige Schritte (OpenCV-Vorverarbeitung, PDF-Bau) laufen in einem Thread-/Process-Pool, damit das UI responsiv bleibt. Die Document-AI-Aufrufe sind netzwerk-I/O-gebunden.
- **OCR-Adapter-Interface:** Jeder OCR-Adapter kennt sein eigenes Seitenlimit und chunkt **intern**. Bildvorverarbeitung und Sandwich-PDF-Bau sind engine-**unabhängig** und liegen gemeinsam darüber. Spätere Engines (Cloud Vision, AWS Textract) docken über dasselbe Interface an.
- **Chunking:** Dokumente werden lokal in Blöcke von ≤ 15 Seiten zerlegt (Online-Limit von Document AI), blockweise verarbeitet und anschließend wieder zu **einem** Gesamt-PDF zusammengeführt — ohne Google-Cloud-Storage-Roundtrip.
- **Sandwich-PDF:** Seitenbild in Farbe (unverändert, ohne Bildaufbereitung) als sichtbare Ebene + unsichtbarer, durchsuchbarer Textlayer aus den OCR-Token-/Bounding-Box-Daten. Kontrast/Graustufen wirken nur auf die OCR-Eingabe.

### Verarbeitungs-Pipeline (Soll)

1. Neue Datei in `scan-in` → **Vollständigkeitsprüfung** (Dateigröße über ein Intervall stabil bzw. `.tmp`/`.part`-Rename abwarten), um Teilverarbeitung großer Scans zu vermeiden.
2. DB-Eintrag `status=pending`, Format-/Typ-Erkennung.
3. **E-Rechnung** (deterministisch, keine KI):
   - XRechnung: `.xml` mit Root `Invoice` (UBL) bzw. `CrossIndustryInvoice` (UN/CEFACT CII), EN-16931-Namespace.
   - ZUGFeRD/Factur-X: PDF mit eingebetteter Datei (`factur-x.xml`, `zugferd-invoice.xml`, `ZUGFeRD-invoice.xml`, `xrechnung.xml`) bzw. XMP-Metadaten.
   - → **unverändert** nach `consume` kopieren, Original nach `processed`, `status=skipped_erechnung`. **Keine** OCR, **keine** Umbenennung, **keine** Paperless-Tags.
4. **OCR-Weg:** Seiten extrahieren → Bildvorverarbeitung pro Seite → Chunking → pro Block Document AI Online-Process → `processed_pages` aktualisieren → Sandwich-PDF bauen → Ergebnis nach `consume` (UID/GID 1000), Original nach `processed`, `status=done`.
5. **Fehler:** `attempt_count < 3` → `next_retry_at = now + 15 min`, `status=pending`. Sonst → Original nach `error`, `status=failed` (kein manueller Retry-Button).

### Datei-Lifecycle & Jobs

- Eingang `scan-in` → Erfolg: Original nach `processed` (auto-Löschung nach 30 Tagen) → endgültiger Fehler: Original nach `error` (bleibt liegen). Ergebnis-PDF stets nach `consume`.
- **Auto-Retry:** nach 15 min, max. 3 Versuche.
- **Retention-Job:** täglich, löscht Dateien in `processed` älter als 30 Tage. DB-Einträge bleiben erhalten.

### Datenmodell (SQLite)

- `documents`: `id, original_filename, source_path, file_hash, status, doc_type, ocr_engine, total_pages, processed_pages, attempt_count, next_retry_at, error_message, output_path, created_at, started_at, finished_at`
  - `status`: `pending | processing | done | skipped_erechnung | failed`
  - `doc_type`: `pdf | tiff | image | erechnung_xml | erechnung_pdf`
- `document_events` (1:n Verlaufs-Log): `id, document_id, timestamp, event_type, message`
  - `event_type`: `detected | preprocessing | ocr_chunk | built_pdf | moved_to_consume | retry_scheduled | skipped_erechnung | failed | done`

## Konfiguration (ENV)

Sämtliche Einstellungen laufen über Umgebungsvariablen — keine Config-Dateien für Laufzeitparameter. Wichtige Variablen:
`OCR_PROVIDER`, `GCP_PROJECT_ID`, `DOCAI_LOCATION` (`eu`), `DOCAI_PROCESSOR_ID`, `GOOGLE_APPLICATION_CREDENTIALS`, `WATCH_DIR`, `CONSUME_DIR`, `PROCESSED_DIR`, `ERROR_DIR`, `DB_PATH`, `PROCESSED_RETENTION_DAYS`, `RETRY_DELAY_MINUTES`, `RETRY_MAX`, `CHUNK_SIZE_PAGES`,
`DOCAI_MAX_PAGES_PER_MINUTE`, `PREPROCESS_CONTRAST`, `TZ`, `PUID`, `PGID`,
`AUTH_MODE` (`none` oder `oidc`, Standard `none`; der frühere Wert `paperless` verhindert den Start), `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `LECTOR_PUBLIC_URL` (für `oidc`), `LECTOR_SECRET_KEY` (Sitzungsgeheimnis, optional), `SESSION_COOKIE_SECURE` (für HTTPS, Standard false), `FORWARDED_ALLOW_IPS` (Proxy-Konfiguration). Agentenzugang: `FEATURE_AGENT_MCP` (Standard aus), `AGENT_MCP_RATE_PER_MINUTE`, `AGENT_MCP_RATE_BURST`.

Ein `PREPROCESS_AUTOROTATE` und ein `PREPROCESS_DESKEW` gibt es **nicht** (Schritte entfernt, siehe `PROGRESS.md`; ein noch gesetztes `PREPROCESS_DESKEW` wird ignoriert).
Vollständige Liste inkl. der Paperless-/SevDesk-Variablen: `.env.example` und
`feature-documentation/konfiguration.md`.

## Wichtige Vorgaben & Fallstricke

- **Paperless muss `PAPERLESS_OCR_MODE: skip` setzen** (am `webserver`-Service), sonst überschreibt Tesseract den eingebetteten Document-AI-Textlayer.
- **Ausgabe-Eigentümerschaft:** Ergebnis-PDFs nach `consume` mit UID/GID **1000** schreiben (geteilter Ordner mit Paperless).
- **Anmeldung optional:** Standard `AUTH_MODE=none` (anmeldefrei, LAN-Betrieb). Produktiv läuft `AUTH_MODE=oidc` (Anmeldung über die KIT-Plattform, Authentik unter `login.krinke-it.cloud`, öffentlicher Betrieb hinter HTTPS-Proxy). Die frühere Anmeldung über Paperless (`AUTH_MODE=paperless`) ist entfernt; Paperless wird nur noch über das Dienst-Token `PAPERLESS_TOKEN` angesprochen. Siehe `feature-documentation/web-zugang.md` und `feature-documentation/plattform-anmeldung.md`.
- **Explizit ausgeschlossen:** automatische Klassifizierung im Sinn von Dokumenttyp, Tags und Korrespondent (Regeln und Zuordnung bleiben Aufgabe von Paperless; das Bearbeiten von Hand in Lector ist mit `metadaten-pflege` umgesetzt, ohne automatische Zuordnung) und eigenes Scannen.
- **Inhaltliche Auswertung nur für Lector-eigene Abläufe:** Zahldaten für den GiroCode, Zahlart und Fälligkeit (`app/zahlart.py`, deterministisch, siehe `feature-documentation/paperless-integration/zahlart.md`), Empfänger-Vorschlag, Kontext-Einstufung „IT-Consulting“ und SevDesk-Abgleich (Paperless-Integration, standardmäßig aus).
- **Externe Dienste:** Google Document AI (OCR, Kern); optional und nur wenn konfiguriert die SevDesk-API, die Anthropic-API (KI-Empfänger-Vorschlag, Bewertung von Stammdaten-Dubletten) und die KIT-Plattform (Authentik, OIDC-Anmeldung bei `AUTH_MODE=oidc`). Eingehend: Agenten (Paperclip) über den MCP-Endpunkt `/mcp` von Lector, nur mit `FEATURE_AGENT_MCP` und einem Agenten-Token; drei Stufen (siehe `feature-documentation/agenten-zugang/lector-mcp.md`). Weitere Cloud-Anbindungen nicht ohne ausdrückliche Entscheidung.
- **Datei-Upload über Web-UI:** vorhanden, ohne Größenbegrenzung. Der Upload unterliegt dem Zugangsschutz der Oberfläche (bei `AUTH_MODE=oidc` ist Anmeldung erforderlich). Der Upload endet im Eingangsordner; von dort läuft der bestehende Watch-Folder-Weg.
- **E-Rechnungs-Bypass ist deterministisch** — niemals per KI/OCR raten.

## Getroffene Entscheidungen (vormals offene Fragen)

1. **Vollständigkeitserkennung im Watch-Folder:** kombiniert — Rename aus `.tmp`/`.part`/`.crdownload`
   bevorzugt, Größenstabilität über N Sekunden als Fallback.
2. **Bereits durchsuchbare PDFs:** laufen **immer** durch Document AI (einheitliches Ergebnis).
3. **Document-AI-Throttling:** seitenbasiertes Rate-Limit im Worker (`DOCAI_MAX_PAGES_PER_MINUTE`).

---

# Zwingende Regeln (1:1 aus dem PRD übernommen)

## Dokumentations-Richtlinie

> Im Ordner `feature-documentation/` müssen alle neuen Funktionen und Features sowie deren Anpassungen in einzelnen `.md`-Dateien im Markdown-Format dokumentiert werden. Pro Funktion und Markdown eine Datei. Sollte ein Feature aus mehreren Funktionen bestehen, dürfen Unterordner pro Feature angelegt werden. Diese Dokumentation dient vor allem anderen KI-Coding-Agenten zum besseren Verständnis der Codebase.

> Der aktuelle Entwicklungsfortschritt ist fortlaufend neben dem PRD zu dokumentieren — z.B. in einer `PROGRESS.md` neben dem PRD. Dort wird festgehalten, welche MVP-Features bereits umgesetzt sind, welche in Arbeit sind und welche noch ausstehen. So haben alle Beteiligten (Mensch und KI-Agent) jederzeit einen aktuellen Überblick über den Stand der Entwicklung.

## Token-Protokoll (nach jeder Session)

Am Ende JEDER Session hängst du genau eine Zeile an die Datei
`prd/token-log.csv` an. Lege den Ordner `prd/` und die Datei mit Header an,
falls sie noch nicht existieren.

Header (nur einmalig):
`datum;uhrzeit;session_id;modell;input_tokens;output_tokens;tokens_gesamt;geschaetzt;thema`

Pro Session eine Zeile, z. B.:
`2026-06-08;14:32;<session>;<modell>;12000;3400;15400;ja;"Token-Protokoll einrichten"`

Regeln:
- Spalte `geschaetzt` = "ja", wenn keine exakten Zähler verfügbar sind (Standardfall),
  "nein" nur bei belegbaren Werten.
- Semikolon als Trennzeichen (Excel-DE-freundlich), Thema in Anführungszeichen.
- Niemals bestehende Zeilen ändern – nur anhängen.
- Wenn kein verlässlicher Tokenwert bekannt ist: Wert leer lassen statt zu raten
  und `geschaetzt=ja` setzen.

## Graphify — Codebase Knowledge Graph

Dieses Projekt nutzt [Graphify](https://github.com/safishamsi/graphify/tree/v8)
zur strukturierten Codebase-Analyse.

### Setup (einmalig pro Repo)

Wenn `graphify-out/` nicht existiert oder `graphify-out/graph.json` fehlt:

1. Prüfe, ob `graphify` als CLI verfügbar ist (`graphify --version`).
   Falls nicht: `uv tool install graphifyy`
2. Prüfe, ob der Graphify-Skill registriert ist (`~/.claude/skills/graphify/`).
   Falls nicht: `graphify install`
3. Erkenne relevante Dateitypen im Repo und installiere passende Extras:
   - `.pdf` vorhanden → `uv tool install "graphifyy[pdf]"`
   - `.docx` / `.xlsx` vorhanden → `uv tool install "graphifyy[office]"`
   - `.sql` vorhanden → `uv tool install "graphifyy[sql]"`
   - `.mp4` / `.mov` / `.mp3` vorhanden → `uv tool install "graphifyy[video]"`
   - Im Zweifel: `uv tool install "graphifyy[all]"`
4. Baue den Graphen: `/graphify .`
5. Registriere im Global Graph: `graphify global add graphify-out/graph.json --as <repo-name>`
   Verwende den Verzeichnisnamen als `<repo-name>`.
6. Generiere die Architekturübersicht: `graphify export callflow-html`
7. Registriere Graphify für dieses Repo: `graphify claude install`
8. **Nur nach expliziter Freigabe durch den Benutzer:**
   Schlage `graphify hook install` vor (auto-rebuild bei git commit).
   Erkläre kurz, was der Hook tut, und warte auf Bestätigung.

### Nutzung

- Lies `graphify-out/GRAPH_REPORT.md` bevor du Architektur- oder
  Abhängigkeitsfragen beantwortest.
- Nutze `graphify query "<frage>"` für Strukturfragen, bevor du
  manuell Dateien durchsuchst.
- Nutze `graphify explain "<Knoten>"` um einzelne Konzepte zu verstehen.
- Nutze `graphify path "<A>" "<B>"` um Verbindungen zwischen
  Komponenten zu finden.
- Bei `AMBIGUOUS`-Kanten im Graphen: Quellcode gegenchecken.

### Aktualisierung

- Nach größeren Refactorings: `/graphify . --force`
- Nach Änderungen an Docs/PDFs: `/graphify . --update`
- Callflow-Export aktualisieren: `graphify export callflow-html`

## Subagents proaktiv nutzen

- Prüfe bei jeder nicht-trivialen Aufgabe, ob sie sich für die Delegation an einen Subagent (Agent/Task-Tool) eignet – insbesondere bei:
  - breiter Codebase-Recherche (mehr als ~3 Suchanfragen)
  - unabhängigen, parallelisierbaren Teilaufgaben
  - Aufgaben, die viel Kontext (Logs, große Dateien) erzeugen würden
- Wenn eine Delegation sinnvoll ist, schlage sie **aktiv vor**, bevor du selbst loslegst: nenne kurz den Subagent-Typ und warum.
- Bei mehreren unabhängigen Teilaufgaben: schlage vor, sie parallel über mehrere Subagents laufen zu lassen.

### Beispielhafte Subagent-Rollen

Die folgenden Rollen sind **nur Beispiele** zur Orientierung, keine abschließende Liste. Leite passende Subagents jeweils aus der konkreten Aufgabe ab:

- **Dokumentations-Experte** – Erstellt/aktualisiert Doku (z.B. `feature-documentation/`, README, Changelog). Vorschlagen, wenn neue Funktionen ergänzt oder bestehende geändert wurden und die Doku nachgezogen werden muss.
- **Code-Reviewer** – Prüft Diffs auf Bugs, Sicherheitslücken (OWASP), Performance und Stil. Vorschlagen nach größeren Änderungen oder vor einem Commit/PR. **Prüfe aber zuerst, ob bereits Hooks, Review-Gates oder Review-Skills (z.B. pre-commit-Hooks, CI-Checks, ein `/code-review`-Skill oder ein konfiguriertes Stop-Review-Gate) vorhanden sind** – wenn ja, nutze bzw. verweise auf diese, statt einen zusätzlichen Review-Subagent doppelt einzusetzen.
- **Recherche-/Explore-Experte** – Durchsucht die Codebase oder externe Quellen und liefert eine verdichtete Zusammenfassung. Vorschlagen bei "Wo ist X?", "Wie hängt Y zusammen?" oder breiter Architektur-Recherche.
- **Test-/Verifikations-Experte** – Führt Tests, Builds oder Linting aus und meldet nur das Ergebnis zurück. Vorschlagen, bevor eine Änderung als fertig gemeldet wird.
- **Refactoring-Experte** – Nimmt mechanische Umbenennungen/Umstrukturierungen über viele Dateien vor. Vorschlagen bei wiederkehrenden Änderungen an vielen Stellen.
- **Datenbank-/Migrations-Experte** – Prüft Schema-Änderungen und Migrationen auf Sicherheit. Vorschlagen bei Eingriffen in DB-Struktur oder Migrationen.

Diese Rollen kannst du entweder ad-hoc über das Agent/Task-Tool ansprechen oder als feste Subagents unter `~/.claude/agents/` bzw. `.claude/agents/` definieren (mit `use proactively` in der `description`).

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
