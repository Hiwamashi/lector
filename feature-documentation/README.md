# Feature-Dokumentation — Lector

Diese Doku beschreibt die einzelnen Funktionen/Features der Codebase für KI-Coding-Agenten
und Menschen. Pro Feature eine Datei.

## Übersicht der Verarbeitung

```
scan-in → [Watch-Folder] → [Format-/E-Rechnungs-Erkennung]
                               ├─ E-Rechnung → unverändert → consume
                               └─ OCR-Weg → [Seitenextraktion] → [Bildvorverarbeitung]
                                            → [OCR-Adapter (Document AI, Chunking)]
                                            → [Sandwich-PDF] → consume
Original → processed (Erfolg) / error (endgültiger Fehler)
```

## Module ↔ Feature

| Datei | Modul | Feature |
|---|---|---|
| [konfiguration.md](konfiguration.md) | `app/config.py` | ENV-Konfiguration |
| [datenhaltung.md](datenhaltung.md) | `app/db.py`, `app/repository.py`, `app/models.py` | SQLite-Historie |
| [datei-upload.md](datei-upload.md) | `app/main.py`, `app/fileops.py`, `app/templates/`, `app/api.py` | Web-UI & App-Schnittstellen-Datei-Upload |
| [web-zugang.md](web-zugang.md) | `app/auth.py`, `app/main.py`, `app/config.py` | Anmeldung und Zugangsschutz: zwei Modi (`none`, `oidc`), Sitzung, Herkunftsprüfung |
| [plattform-anmeldung.md](plattform-anmeldung.md) | `app/oidc.py`, `app/oidc_flow.py`, `app/main.py`, `app/api.py`, `app/auth.py` | Anmeldung über die KIT-Plattform (OpenID Connect, `AUTH_MODE=oidc`) für Browser und App |
| [app-schnittstelle.md](app-schnittstelle.md) | `app/api.py`, `app/auth.py`, `app/main.py` | REST-API für iOS-App (Bearer-Token, Vorgänge, Upload, Events) |
| [watch-folder.md](watch-folder.md) | `app/watcher.py`, `app/worker.py` | Watch-Folder, Queue, Worker |
| [format-erkennung-erechnung.md](format-erkennung-erechnung.md) | `app/detection.py` | Format-Routing & E-Rechnungs-Bypass |
| [bildvorverarbeitung.md](bildvorverarbeitung.md) | `app/pages.py`, `app/preprocessing.py` | Seitenextraktion & Vorverarbeitung |
| [ocr-adapter.md](ocr-adapter.md) | `app/ocr/` | OCR-Adapter-Interface & Document AI |
| [sandwich-pdf.md](sandwich-pdf.md) | `app/pdfbuilder.py` | Durchsuchbares Sandwich-PDF |
| [pipeline-lifecycle-retry.md](pipeline-lifecycle-retry.md) | `app/pipeline.py`, `app/fileops.py` | Pipeline, Lifecycle, Auto-Retry |
| [seitenobergrenze.md](seitenobergrenze.md) | `app/pages.py`, `app/pipeline.py`, `app/decisions.py` | Seitenobergrenze, Wartezustand & Freigabe |
| [chunk-teilergebnisse.md](chunk-teilergebnisse.md) | `app/ocr/base.py`, `app/ocr/documentai.py`, `app/repository.py` | Bewahrte OCR-Teilergebnisse |
| [retention.md](retention.md) | `app/retention.py` | Retention-Job |
| [web-ui-sse.md](web-ui-sse.md) | `app/main.py`, `app/events.py`, `app/templates/`, `app/static/` | Web-UI & Live-Updates |
| [ui-erscheinungsbild.md](ui-erscheinungsbild.md) | `app/static/app.css`, `app/static/app.js` (Markierung) | Farbtokens, Dunkel-Modus, Zustände, Aufleuchten |
| [ui-texte.md](ui-texte.md) | `app/main.py` (Labels, Filter), `app/templates/**` | Anzeigenamen, Betragsformat, Leer-/Fehlerzustände, Glossar |
| [paperless-integration/](paperless-integration/README.md) | `app/paperless.py`, `app/girocode.py`, `app/sevdesk.py`, `app/paperless_sync.py` | GiroCode-Anzeige, SevDesk-Export (entkoppelt) Dokumentansicht mit Seitenleiste ([dokumentansicht.md](paperless-integration/dokumentansicht.md)) und Archiv aller Paperless-Dokumente ([archiv.md](paperless-integration/archiv.md)) |
| [paperless-integration/scan-verknuepfung.md](paperless-integration/scan-verknuepfung.md) | `app/paperless_link.py`, `app/pipeline.py` (Ablage), `app/paperless.py` (`find_documents`), `app/main.py` (`/documents/{id}/original`), `app/templates/partials/document_panel.html` | Verknüpfung Vorgang ↔ Paperless-Dokument über die Prüfsumme, Altbestand über Dateinamen, Original-Vorschau, Vorgangsleiste, Filter „Nicht in Paperless“ |
| [startvalidierung-und-healthcheck.md](startvalidierung-und-healthcheck.md) | `app/config.py`, `app/main.py`, `app/worker.py`, `app/repository.py` | Startvalidierung, `/healthz`, Container-`HEALTHCHECK` |
| [docker-deployment.md](docker-deployment.md) | `Dockerfile`, `docker-compose.example.yml` | Deployment |
| [registry-deployment.md](registry-deployment.md) | `.github/workflows/image.yml` | Image-Auslieferung per GitHub Actions in die Scaleway-Registry (Ausrollen: Repository `nas-stacks`) |
| [agenten-zugang/](agenten-zugang/README.md) | `docker-compose.example.yml` (Dienst `paperless-mcp`) | MCP-Zugang der KI-Agents auf Paperless (kein Lector-Code) |
| [agenten-zugang/lector-mcp.md](agenten-zugang/lector-mcp.md) | `app/mcp/`, `app/web_agents.py`, `app/auth.py` | Lector-MCP für Agenten: Endpunkt `/mcp`, Stufen, Werkzeuge, Agenten-Tokens |
| [ios-app/](ios-app/README.md) | `ios/` | Native SwiftUI-App für iOS: Einrichtung, Anmeldung, Historie, Live-Updates, Scanner, Fotoauswahl, Share Extension, PDF-Erzeugung; Alltag-Bereiche Archiv, Dokumentansicht und Pflege, Rechnungen mit GiroCode und SevDesk, Empfänger ([bereiche.md](ios-app/bereiche.md), [archiv-und-pflege.md](ios-app/archiv-und-pflege.md), [rechnungen-und-sevdesk.md](ios-app/rechnungen-und-sevdesk.md), [empfaenger-und-vorgang.md](ios-app/empfaenger-und-vorgang.md)) |

## Bewusste Abweichungen vom PRD-Tech-Stack

- **UI ohne HTMX/Tailwind-CDN:** Da der Betrieb LAN-only und ohne Cloud-Anbindung erfolgen
  soll (PRD §3.3) und kein Node-Buildchain gewünscht ist, nutzt das UI serverseitiges Jinja2,
  ein handgeschriebenes, offline-fähiges `app/static/app.css` (im „Werkstatt"-Look) und
  schlankes Vanilla-JS für SSE-getriebene Fragment-Aktualisierungen statt einer
  HTMX-/Tailwind-Laufzeitabhängigkeit. Funktional identisch zur PRD-Vorgabe (Live-Updates via SSE).
- **PDF-Rasterung mit `pypdfium2`:** Für das Rendern von PDF-Seiten zu Bildern (Voraussetzung
  für Vorverarbeitung + Sandwich-Bau) wurde `pypdfium2` ergänzt — keine System-Abhängigkeit,
  pip-installierbar.
