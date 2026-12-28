# Konfiguration (ENV)

**Modul:** `app/config.py` · **Klasse:** `Settings` (pydantic-settings)

Sämtliche Einstellungen kommen ausschließlich aus Umgebungsvariablen (PRD §4.5). Für lokale
Entwicklung wird optional eine `.env` gelesen (`.env.example` als Vorlage).

## Wichtige Felder

| ENV | Default | Bedeutung |
|---|---|---|
| `OCR_PROVIDER` | `documentai` | Wahl des OCR-Adapters |
| `GCP_PROJECT_ID` / `DOCAI_PROCESSOR_ID` | — | Document-AI-Identität |
| `DOCAI_LOCATION` | `eu` | Region (Endpoint `<loc>-documentai.googleapis.com`) |
| `GOOGLE_APPLICATION_CREDENTIALS` | — | Pfad zur Service-Account-JSON |
| `WATCH_DIR`/`CONSUME_DIR`/`PROCESSED_DIR`/`ERROR_DIR`/`DB_PATH` | `/scan-in` … | Ordner & DB |
| `PROCESSED_RETENTION_DAYS` | 30 | Retention im processed-Ordner |
| `RETRY_DELAY_MINUTES` / `RETRY_MAX` | 15 / 3 | Auto-Retry |
| `CHUNK_SIZE_PAGES` | 15 | Obergrenze Block-Seiten (deckelt das Engine-Limit) |
| `MAX_PAGES_PER_DOCUMENT` | 100 | Obergrenze Seiten je Dokument vor dem OCR-Aufruf; darüber wird angehalten statt verarbeitet. 0 = aus. Siehe [seitenobergrenze.md](seitenobergrenze.md) |
| `CHUNK_CACHE_RETENTION_DAYS` | 7 | Verfallsfrist bewahrter OCR-Teilergebnisse; 0 = kein Verfallen (abgeschlossene Vorgaenge werden trotzdem geraeumt). Siehe [chunk-teilergebnisse.md](chunk-teilergebnisse.md) |
| `PREPROCESS_CONTRAST` | true | Kontrast/Graustufen nur für die OCR-Eingabe; die sichtbare Ebene bleibt in Farbe. Lector dreht keine Seiten (Orientierung übernimmt Document AI). `PREPROCESS_DESKEW` entfällt und wird ignoriert. Siehe [bildvorverarbeitung.md](bildvorverarbeitung.md) |
| `POLL_INTERVAL_SECONDS` | 2.0 | Scan-Frequenz des Watch-Folders |
| `STABILITY_WINDOW_SECONDS` | 6.0 | Größenstabilitäts-Fenster |
| `PARTIAL_SUFFIXES` | `.tmp,.part,.crdownload` | nie-fertig-Suffixe |
| `DOCAI_MAX_PAGES_PER_MINUTE` | 120 | Throttling gegen Quota |
| `PUID`/`PGID` | 1000 | Eigentümerschaft der Ausgabe in `consume` |
| `TZ` | `Europe/Berlin` | Zeitzone für alle angezeigten Uhrzeiten (Verlauf, Listen, Meldungen). Umrechnung zentral in `app/zeit.py` (`ortszeit()`); die Zonendaten liefert das Python-Paket `tzdata`, unabhängig vom Basis-Image. Ein unbekannter Wert fällt auf `Europe/Berlin` zurück |
| `AUTH_MODE` | `none` | Zugangsmodus: `none` (offen) oder `oidc` (Anmeldung über die KIT-Plattform). Der frühere Wert `paperless` entfällt: Ein gesetztes `AUTH_MODE=paperless` bricht den Start mit einer Meldung ab, die `AUTH_MODE=oidc` als Abhilfe nennt. `PAPERLESS_URL` ist für die Anmeldung nicht nötig. Siehe [web-zugang.md](web-zugang.md) |
| `OIDC_ISSUER` | — | Pflicht bei `AUTH_MODE=oidc`, `https`. Aussteller der Anwendung „lector“ bei der Plattform, mit abschließendem `/`. Aus der Aussteller-Adresse folgt die Discovery |
| `OIDC_CLIENT_ID` | — | Pflicht bei `AUTH_MODE=oidc`. Client-Kennung; Herkunft Keeper `platform/lector-oidc` |
| `OIDC_CLIENT_SECRET` | — | Pflicht bei `AUTH_MODE=oidc`. Client-Geheimnis; Herkunft Keeper `platform/lector-oidc`, nur in der Stack-Umgebung, nie im Repo, nie in Antworten oder im Protokoll |
| `LECTOR_PUBLIC_URL` | — | Pflicht bei `AUTH_MODE=oidc`, `https`, ohne Pfad, Query und Fragment (sonst Beanstandung beim Start; ein einzelner `/` ist erlaubt). Feste öffentliche Adresse des Dienstes; die Redirect-URI ist `<Adresse>/login/callback` |
| `LECTOR_SECRET_KEY` | — | Signierschlüssel Sitzungs-Cookies (bei `AUTH_MODE=oidc`). Leer = Datei `session.key` neben der DB. Siehe [web-zugang.md](web-zugang.md) |
| `SESSION_COOKIE_SECURE` | false | true = Cookie nur über HTTPS (Betrieb hinter TLS-Proxy). Nur bei `AUTH_MODE=oidc` und HTTPS sinnvoll. Siehe [web-zugang.md](web-zugang.md) |
| `FORWARDED_ALLOW_IPS` | — | uvicorn vertraut `X-Forwarded-*`-Headern nur von dieser Adresse (Proxy-Konfiguration). Siehe [web-zugang.md](web-zugang.md#proxy-einrichtung-öffentlicher-betrieb) |

## Paperless-Verknüpfung

Gilt für den Verknüpfungsjob (`app/paperless_link.py`), der ohne `FEATURE_PAPERLESS_SYNC` läuft,
sobald `PAPERLESS_URL` und `PAPERLESS_TOKEN` gesetzt sind. Beschreibung in
[paperless-integration/scan-verknuepfung.md](paperless-integration/scan-verknuepfung.md).

| ENV | Default | Bedeutung |
|---|---|---|
| `PAPERLESS_URL` | leer | Adresse der Paperless-Instanz. Ohne Adresse und Token läuft der Verknüpfungsjob nicht |
| `PAPERLESS_TOKEN` | leer | Zugangsschlüssel für Paperless. Ohne Adresse und Token läuft der Verknüpfungsjob nicht |
| `PAPERLESS_LINK_INTERVAL_SECONDS` | `300.0` | Takt des Verknüpfungsjobs in Sekunden. Muss größer als 0 sein, sonst Startfehler. Der erste Lauf beginnt beim Start, ein voller Nachhol-Stapel verkürzt die Pause auf 5 Sekunden |

## SevDesk-Export und Export-Übersicht

Gilt nur, wenn `FEATURE_PAPERLESS_SYNC` und `FEATURE_SEVDESK_EXPORT` aktiv sind. Die Defaults
stammen aus `app/config.py` (`Settings`). Die Erläuterungen stehen in
[paperless-integration/](paperless-integration/README.md).

| ENV | Default | Bedeutung |
|---|---|---|
| `FEATURE_SEVDESK_EXPORT` | `false` | Schalter für den Beleg-Export nach SevDesk. Startprüfungen siehe unten |
| `SEVDESK_API_TOKEN` | leer | API-Token; Pflicht bei aktivem Schalter |
| `SEVDESK_BASE_URL` | `https://my.sevdesk.de/api/v1` | Basis-URL der SevDesk-API |
| `SEVDESK_TAG` | `sevdesk` | Paperless-Tag, der den Tag-Weg auslöst |
| `SEVDESK_AUTO_EXPORT` | `false` | `true`: Tag-Weg exportiert ohne Bestätigung, sofern keine Prüfgründe bestehen. Rückfragen und harte Sperren gelten weiterhin. Der Auto-Export läuft erst nach mindestens einem erfolgreichen Belegabruf; vorher bleiben Rechnungen `queued` |
| `SEVDESK_CONTEXT_LABEL` | `IT-Consulting` | Option im Paperless-Feld „Empfänger“, die den Geschäftskontext bezeichnet. Wird beim Export gesetzt; Einstufung und KI-Abfrage verwenden sie. Randleerraum wird entfernt, Vergleiche ignorieren Groß-/Kleinschreibung |
| `SEVDESK_CONTEXT_MIN_CONFIDENCE` | `0.75` | Ab dieser Konfidenz (größer 0 bis 1) gilt eine Rechnung als „IT-Consulting“. Bei aktivem SevDesk-Export sind Werte außerhalb ein Startfehler (siehe unten) |
| `SEVDESK_MATCH_WINDOW_DAYS` | `14` | Datumsfenster in Tagen (inklusive) um das Rechnungsdatum für ähnliche Belege |
| `SEVDESK_MATCH_MIN_SCORE` | `0.4` | Mindest-Score (0 bis 1) für einen ähnlichen Treffer |
| `SEVDESK_VOUCHER_SYNC_MINUTES` | `60` | Abstand zwischen zwei Abrufen der SevDesk-Belege in Minuten |
| `SEVDESK_ACCOUNT_DATEV_ID` | leer | Buchungskonto (`accountDatev`-ID, nur Ziffern) für die Belegposition mit Betrag. Ohne Wert bleibt der Beleg ohne Summe |
| `CF_RECIPIENT` | `Empfänger` | Name des select-Feldes in Paperless (siehe [empfaenger-zuordnung.md](paperless-integration/empfaenger-zuordnung.md)) |
| `FEATURE_CORRESPONDENT_LLM` | ohne Angabe | KI-Bewertung beim Zusammenführen von Korrespondenten. Ohne Angabe an, sobald `ANTHROPIC_API_KEY` gesetzt ist; `false` schaltet ab; `true` ohne Schlüssel ist ein Startfehler. Gesendet werden nur Namen und Dokumentzahlen. Im Code: `Settings.correspondent_llm_enabled` |
| `CORRESPONDENT_LLM_MODEL` | wie `RECIPIENT_LLM_MODEL` (`claude-sonnet-4-6`) | Modell der KI-Bewertung der Korrespondenten-Kandidaten |

Die Konto-ID lässt sich über `GET /ReceiptGuidance/forAllAccounts` der SevDesk-API nachschlagen
(siehe [sevdesk-export.md](paperless-integration/sevdesk-export.md#befund-sevdesk-systemversion-20-2026-11-01)).

Die Werte für Fenster und Mindest-Score wirken auf die Rückfragegründe („mögliche Dublette“) und
damit auf den Tag-Weg: Ein Treffer über der Schwelle hält den Auto-Export an. Ein Export wird durch
sie nicht ausgelöst. Die Konfidenzschwelle wirkt nur auf die Anzeige und den Filter „IT-Consulting“.

Für Rechnungen im Status `uncertain` gelten Belege ohne Summe als Kandidaten. Die Mindest-Score-
Schwelle gilt dafür genauso (siehe [sevdesk-abgleich.md](paperless-integration/sevdesk-abgleich.md)).

## Zahlart und Fälligkeit (Paperless-Integration)

Gilt nur mit `FEATURE_PAPERLESS_SYNC`. Erläuterung in [paperless-integration/zahlart.md](paperless-integration/zahlart.md).

| ENV | Default | Bedeutung |
|---|---|---|
| `CF_PAYMENT_METHOD` | `Zahlart` | Name des Auswahlfeldes „Zahlart“ in Paperless. Optionen: Überweisung, Lastschrift, Karte/PayPal, Bereits bezahlt, Unbekannt. Fehlen Feld oder Optionen, legt Lector sie nur bei `PAPERLESS_AUTO_CREATE_FIELDS=true` an |
| `CF_DUE_DATE` | `Fällig am` | Name des Datumsfeldes für die Fälligkeit in Paperless |
| `PAYMENT_BACKFILL_BATCH` | `50` | Rechnungen ohne Zahlart, die ein Sync-Lauf nachträglich erkennt (mindestens 1) |

## Agenten-Zugang über MCP

Gilt unabhängig von den Paperless- und SevDesk-Schaltern. Die Werkzeuge hängen zusätzlich an ihren Features (Übersicht in [agenten-zugang/lector-mcp.md](agenten-zugang/lector-mcp.md)).

| ENV | Default | Bedeutung |
|---|---|---|
| `FEATURE_AGENT_MCP` | `false` | Schaltet den Endpunkt `/mcp` und die Seite „Agenten-Zugänge“ (`/agenten`) frei. Aus: `/mcp` antwortet 404. Siehe [lector-mcp.md](agenten-zugang/lector-mcp.md) |
| `AGENT_MCP_RATE_PER_MINUTE` | `60` | Anfragen je Minute und Client-Adresse am Endpunkt. Mindestwert 1 (Feldprüfung der Einstellungen) |
| `AGENT_MCP_RATE_BURST` | `20` | Kurzfristig erlaubte Anfragen über dem Minutenwert. Mindestwert 1 (Feldprüfung der Einstellungen) |

## Hinweise

- `get_settings()` ist `lru_cache`-gecached; in Tests `get_settings.cache_clear()` aufrufen,
  wenn ENV zur Laufzeit geändert wird.
- `Settings.ensure_dirs()` legt alle Arbeitsordner und das DB-Verzeichnis an.
- `partial_suffix_list` parst `PARTIAL_SUFFIXES` zu einer normalisierten Liste.

## Startvalidierung: was beim Start Pflicht ist

`validate_settings(settings) -> list[str]` (`app/config.py`) prüft ein bereits aufgebautes
`Settings`-Objekt und gibt alle Beanstandungen zurück (leere Liste = gültig). Sie wirft
selbst nicht und bricht nicht beim ersten Fund ab — Details zum Ablauf, zur Begründung und
zum Health-Endpunkt stehen in
[startvalidierung-und-healthcheck.md](startvalidierung-und-healthcheck.md); hier nur die
Tabelle, welche Angabe unter welcher Bedingung Pflicht ist.

| Prüfung | Bedingung |
|---|---|
| `OCR_PROVIDER` ist ein bekannter Wert | immer |
| `GCP_PROJECT_ID`, `DOCAI_PROCESSOR_ID`, `DOCAI_LOCATION` nicht leer | wenn die gewählte Engine sie braucht (deklariert in `_ENGINE_REQUIRED_FIELDS`) |
| `GOOGLE_APPLICATION_CREDENTIALS` gesetzt **und** lesbare Datei | wenn die gewählte Engine sie braucht |
| `RETRY_DELAY_MINUTES` mindestens 1 | wenn `RETRY_MAX` > 0 (sonst wird nie wiederholt, der Wert bliebe folgenlos) |
| `PAPERLESS_URL`, `PAPERLESS_TOKEN` nicht leer | wenn `FEATURE_PAPERLESS_SYNC` gesetzt |
| `SEVDESK_API_TOKEN` nicht leer, `FEATURE_PAPERLESS_SYNC` aktiv | wenn `FEATURE_SEVDESK_EXPORT` gesetzt (exportierbare Rechnungen entstehen ausschließlich im Paperless-Sync) |
| `ANTHROPIC_API_KEY`, `PAPERLESS_URL`, `PAPERLESS_TOKEN` nicht leer | wenn `FEATURE_RECIPIENT_LLM` gesetzt (die Empfänger-Verwaltung braucht die Paperless-Anbindung unabhängig von `FEATURE_PAPERLESS_SYNC`) |
| `ANTHROPIC_API_KEY` nicht leer | wenn `FEATURE_CORRESPONDENT_LLM` ausdrücklich `true` ist (ohne Angabe ist die KI-Bewertung an, sobald der Schlüssel gesetzt ist; `false` schaltet sie ab) |
| `SEVDESK_CONTEXT_MIN_CONFIDENCE` liegt über 0 und höchstens 1; `SEVDESK_MATCH_MIN_SCORE` liegt zwischen 0 und 1 | wenn `FEATURE_SEVDESK_EXPORT` gesetzt |
| `SEVDESK_MATCH_WINDOW_DAYS` und `SEVDESK_VOUCHER_SYNC_MINUTES` sind größer als 0 | wenn `FEATURE_SEVDESK_EXPORT` gesetzt |
| `SEVDESK_CONTEXT_LABEL` ist nicht leer (nach Entfernen von Leerzeichen) | wenn `FEATURE_SEVDESK_EXPORT` gesetzt |
| `SEVDESK_ACCOUNT_DATEV_ID` besteht nur aus Ziffern (leer = nicht gesetzt) | wenn `FEATURE_SEVDESK_EXPORT` gesetzt |
| `PAPERLESS_LINK_INTERVAL_SECONDS` größer als 0 | immer |
| Arbeitsordner (`WATCH_DIR`, `CONSUME_DIR`, `PROCESSED_DIR`, `ERROR_DIR`) und Verzeichnis von `DB_PATH` beschreibbar | immer (eigene Schreibprobe, siehe unten) |

Der Provider-Vergleich ist **case-insensitiv**, konsistent zu `get_adapter()`
(`app/ocr/__init__.py`), das `OCR_PROVIDER` ebenfalls über `.lower()` auflöst.

### Was bewusst nicht geprüft wird

- **`CHUNK_SIZE_PAGES`:** `DocumentAiAdapter.page_limit` (`app/ocr/documentai.py:94-98`)
  klemmt den Wert per `min()` auf das Engine-Limit (`DOCAI_ONLINE_PAGE_LIMIT = 15`) und
  behandelt jeden Wert **≤ 0** als „nimm das Engine-Limit". Ein Wert von `0` heißt also
  **nicht** „kein Block wird verarbeitet", und ein Wert über 15 wird **nicht** von der
  Engine abgelehnt — es gibt nichts abzuwenden, deshalb keine Startprüfung dafür.
- **`MAX_PAGES_PER_DOCUMENT`, `PROCESSED_RETENTION_DAYS`, `CHUNK_CACHE_RETENTION_DAYS`,
  `DOCAI_MAX_PAGES_PER_MINUTE`:** Für alle vier bedeutet **≤ 0** vereinbart „abgeschaltet",
  kein Fehler.
- **`RETRY_MAX` ≤ 0** heißt faktisch „kein Wiederholversuch" — eine zulässige Einstellung.
  Genau deshalb ist `RETRY_DELAY_MINUTES` dann auch selbst nicht mehr Pflicht (siehe oben).
- **Keine Gültigkeitsprüfung.** Kein Netzwerkzugriff, kein Parsen der Credentials-Datei.
  Geprüft wird Vorhandensein, Typ, Wertebereich, Lesbarkeit — nicht, ob ein Token gilt.

`RETRY_DELAY_MINUTES` ist der wichtigste geprüfte Zähler — und auch nur, solange `RETRY_MAX`
> 0 ist. Bei ≤ 0 liegt `retry_at` (`app/repository.py`) im Jetzt oder in der Vergangenheit,
die Pause zwischen den Versuchen entfällt vollständig, und ein dauerhaft scheiterndes
Dokument verbraucht alle Versuche in Sekunden — jeden mit einem vollen, bezahlten
OCR-Aufruf. Findet mangels `RETRY_MAX` > 0 ohnehin kein Wiederholversuch statt, kostet ein
zu kurzes `RETRY_DELAY_MINUTES` nichts, und die Prüfung entfällt.

Der zweite geprüfte Zähler ist `PAPERLESS_LINK_INTERVAL_SECONDS` (immer, muss größer als 0 sein).
Er steuert nur den Takt des Verknüpfungsjobs, siehe [Paperless-Verknüpfung](#paperless-verknüpfung).
