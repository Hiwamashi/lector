# App-Schnittstelle — JSON-REST-API

**Module:** `app/api.py` (Routen, Fehlerformat, Ausgabemodelle, Funktionsauskunft, Plattform-Anmeldung der App), `app/api_paperless.py` (Archiv, Paperless-Dokumente, Pflege, Empfänger), `app/api_invoices.py` (Rechnungen, SevDesk), `app/dateiauslieferung.py` (Vorschau und Original), `app/auth.py` (Zugangsschlüssel, Bearer-Token-Weiche), `app/main.py` (gemeinsamer Kern: `authenticate`, `accept_uploads`, `UploadOutcome`; Einhängen der Router)

## Zweck und Abgrenzung

Die REST-API (`/api/v1/`) liefert dieselben Daten und Aktionen wie die Weboberfläche, maschinenlesbar als JSON. Die Schnittstelle ist ausdrücklich **nicht für Browser anderer Herkunft** gedacht (kein CORS). Sie dient der iOS-App über `Authorization: Bearer`-Token und läuft im Container auf demselben uvicorn-Prozess wie die HTML-Routen.

Anmeldung, Upload und Entscheidungen (Freigabe/Verwerfen) teilen ihren Kern mit den HTML-Routen statt ihn zu duplizieren. Das Modul `app/api.py` ist eine dünne Schicht: kein neuer Geschäftscode, keine Schemaänderung, keine neuen Abhängigkeiten.

Die Paperless- und Rechnungsendpunkte liegen in `app/api_paperless.py` und `app/api_invoices.py`; `app/main.py` hängt alle drei Router ein. Die Fachlogik bleibt in `PaperlessSync` und `Repository`; die Routen übersetzen nur Anfrage und Antwort. Die Bereiche `archive`, `invoices`, `recipients`, `recipient_suggestions` und `sevdesk` lassen sich pro Installation abschalten (siehe Funktionsauskunft).

## Endpunkte

### Selbstauskunft (offen)

```
GET /api/info
```

Ohne Anmeldung erreichbar. Antwort (200):

```json
{
  "service": "lector",
  "api_version": 1,
  "auth_mode": "oidc" oder "none"
}
```

Die Antwort nennt im Modus `oidc` weder Aussteller noch Client-Kennung der Plattform-Anmeldung.

Die Route liegt bewusst nicht unter `/api/v1/`. Nur so kann die App die Schnittstellenversion erfragen, bevor sie weiß, welche sie sprechen muss.

### Funktionsauskunft

```
GET /api/v1/features
Authorization: Bearer <token>
```

Antwort (200), Beispielwerte:

```json
{
  "archive": true,
  "invoices": true,
  "recipients": false,
  "recipient_suggestions": false,
  "sevdesk": false
}
```

Jeder Schlüssel ist ein Bereich; sein Wert kommt aus einer Eigenschaft von `PaperlessSync` (`feature_flags` in `app/api.py`):

| Bereich | Eigenschaft in `PaperlessSync` | Gilt für |
|---|---|---|
| `archive` | `view_enabled` | Archiv, Stammdaten, Dokumentansicht, Vorschau, Pflege (Metadaten, Notizen, Löschen) |
| `invoices` | `enabled` | Rechnungsliste, Rechnungsdetail, Zahldaten, „überwiesen“ |
| `recipients` | `recipient_enabled` | Empfängerliste, Empfänger setzen |
| `recipient_suggestions` | `recipient_llm_enabled` | KI-Vorschlag für Empfänger |
| `sevdesk` | `sevdesk_enabled` | SevDesk-Export, Belegabgleich, SevDesk-Stand |

Die Route `/api/v1/features` selbst hängt an keinem Bereich. Eine Route eines abgeschalteten Bereichs antwortet mit 404 `feature_disabled` (Meldung: „Diese Funktion ist nicht eingerichtet.“), ohne Paperless zu fragen.

### Anmeldung

#### Keine Anmeldung mit Passwort

Eine Anmeldung der App mit Nutzername und Passwort (`POST /api/v1/login`) gibt es nicht mehr. Die Route ist entfernt: Im Modus `none` und mit gültiger Sitzung antwortet der Dienst mit 404, ohne Sitzung im Modus `oidc` greift zuerst die Zugangsprüfung (401, `not_authenticated`). Apps melden sich über die vermittelte Plattform-Anmeldung an (nächster Abschnitt); der Zugangsschlüssel bleibt derselbe.

#### Plattform-Anmeldung der App (offen, nur im Modus `oidc`)

Im Modus `AUTH_MODE=oidc` meldet sich die App über die KIT-Plattform an. Lector vermittelt: Die App erhält nie Plattform-Schlüssel, sondern über einen kurzlebigen Einmalcode einen Zugangsschlüssel (`Bearer`-Token, Aufbau siehe unten). Hintergrund, Speicher und Browser-Ablauf: [plattform-anmeldung.md](plattform-anmeldung.md).

```
App                          Lector                               Plattform
 | PKCE v, c = S256(v)         |                                      |
 |--ASWebAuthSession---------->| GET /api/v1/login/start?challenge=c  |
 |                             |  pending[state] = {nonce, pkce, c}   |
 |                             |--302 authorize --------------------->|
 |                             |<-- 302 /login/callback?code&state ---|
 |                             |  Token-Tausch, ID-Token prüfen,      |
 |                             |  Sitzung anlegen, Einmalcode (c, sid)|
 |<-302 me.krinke.lector://anmeldung?code=otc                          |
 |--POST /api/v1/login/exchange {code: otc, verifier: v}-->|           |
 |<-- 200 {token, username}                                 |           |
```

##### `GET /api/v1/login/start?challenge=<c>`

Ohne Anmeldung erreichbar, auch über die Adresse im lokalen Netz. `challenge` ist `base64url(SHA-256(verifier))` ohne Auffüllung (43 Zeichen aus `A-Z a-z 0-9 - _`). Antwort 302 zur Plattform (kein JSON); Lector merkt sich die begonnene Anmeldung 10 Minuten im Speicher (höchstens 1000, ohne Verdrängung). Die Rückkehradresse ist fest `me.krinke.lector://anmeldung`; die App übergibt keine. Ein Parameter `redirect_uri` oder `redirect` mit einem anderen Wert wird abgelehnt, ohne dorthin zu leiten.

Nach der Anmeldung bei der Plattform leitet Lector (Callback `GET /login/callback`) mit 302 auf `me.krinke.lector://anmeldung?code=<Einmalcode>`. Der Einmalcode ist 256 bit lang, gilt zwei Minuten, genau einmal und ist an die Sitzung und die `challenge` gebunden. 
**Fehler-Rückkehr:** Scheitert eine App-Anmeldung (beim Start oder bei der Rückkehr von der Plattform), antwortet Lector mit 302 auf `me.krinke.lector://anmeldung?error=<grund>`, nie mit JSON oder HTML im Anmeldefenster. Die App wertet `error` statt `code` aus:

| `error` | Bedeutung |
|---|---|
| `platform_unavailable` | Die Plattform ist nicht erreichbar oder antwortet mit einem Serverfehler |
| `denied` | Die Plattform hat abgelehnt oder die Person hat dort abgebrochen |
| `throttled` | Zu viele Starts (je Client-IP höchstens 10 in 10 Minuten) oder der Speicher der begonnenen Anmeldungen ist voll |
| `failed` | alles andere: Token-Prüfung, fehlender Code, Speicher der Einmalcodes voll |

Der Protokolleintrag nennt den Grund, nie Code, Token oder Geheimnis.

| HTTP | `error.code` | Grund |
|---|---|---|
| 400 | `invalid_request` | `challenge` fehlt oder hat das falsche Format, oder eine abweichende Rückkehradresse wurde verlangt (Fehler der App, daher JSON statt Fehler-Rückkehr) |
| 404 | `not_found` | Modus `none` |

Ein 503 `platform_unavailable` gibt es beim Start nicht mehr; der Fall kommt als `error=platform_unavailable` zurück.

##### `POST /api/v1/login/exchange`

```
Content-Type: application/json
```

```json
{ "code": "<Einmalcode>", "verifier": "<PKCE-code_verifier der App>" }
```

Erfolg (200):

```json
{ "token": "iTdDzNTIqcEcEr3...", "username": "sascha" }
```

Lector vergleicht `S256(verifier)` zeitkonstant mit der `challenge` vom Start. Jeder Fehlschlag (unbekannter, abgelaufener oder bereits eingelöster Code, falscher Nachweis) antwortet gleich, damit nicht erkennbar wird, welche Angabe falsch war. Nach einem falschen Nachweis ist der Code verbraucht (und seine Sitzung gelöscht). Der Pfad ist von der Herkunftsprüfung ausgenommen (ein Browser sendet ihn nie selbst), verlangt dafür aber `Content-Type: application/json`.

| HTTP | `error.code` | Grund |
|---|---|---|
| 401 | `invalid_credentials` | Einlösung fehlgeschlagen (Meldung: „Anmeldung fehlgeschlagen. Bitte Angaben prüfen.“) |
| 415 / 422 | `invalid_request` | kein JSON bzw. Felder fehlen |
| 404 | `not_found` | Modus `none` |

Der Schlüssel funktioniert anschließend wie jeder andere (`/api/v1/documents`, `/events`, Abmelden).

#### Logout

```
POST /api/v1/logout
Authorization: Bearer <token>
```

Antwort: 204 No Content

Beendet genau diese Sitzung; andere Sitzungen derselben Person (z. B. im Browser) bleiben bestehen. Im Anmeldemodus (`oidc`) vorhanden, im Modus `none` 404. Im Modus `oidc` beendet es nur die Sitzung bei Lector, nicht die der Plattform.

### Vorgänge (Dokumenten)

#### Liste

```
GET /api/v1/documents?status=<Zustand>&q=<Text>&period=<Zeitraum>&limit=<Zahl>&offset=<Zahl>
Authorization: Bearer <token>
```

Antwort (200):

```json
{
  "documents": [
    {
      "id": 42,
      "original_filename": "scan_2026-10-12.pdf",
      "status": "done",
      "doc_type": "pdf",
      "total_pages": 5,
      "processed_pages": 5,
      "attempt_count": 1,
      "next_retry_at": null,
      "error_message": null,
      "page_limit_approved": false,
      "created_at": "2026-10-12T10:30:45Z",
      "started_at": "2026-10-12T10:30:50Z",
      "finished_at": "2026-10-12T10:31:15Z",
      "paperless_id": 1234,
      "paperless_link": "linked"
    }
  ],
  "counts": {
    "pending": 0,
    "processing": 0,
    "blocked": 2,
    "done": 42,
    "skipped_erechnung": 5,
    "failed": 1
  },
  "limit": 200,
  "offset": 0
}
```

**Parameter:**

- `status`: Zustand zum Filtern (`pending`, `processing`, `blocked`, `done`, `skipped_erechnung`, `failed`). Unbekannte Werte werden ignoriert. Standard: alle.
- `q`: Freitext-Suche im Dateinamen. Standard: keine.
- `period`: Zeitraum zum Filtern (`today`, `week`, `month`, `all`). Unbekannte Werte werden ignoriert. Standard: `all`.
- `limit`: Einträge pro Anfrage (1–200, Standard 200). Wird auf diesen Bereich begrenzt, größere Werte nicht abgelehnt.
- `offset`: Startposition (ab 0). Wird auf Werte ≥ 0 begrenzt.

Die Antwort nennt die tatsächlich verwendeten `limit` und `offset`. `counts` gilt ungefiltert für den gesamten Bestand (alle Zustände, alle Zeiträume).

**Paperless-Bezug (Liste und Detail):** Jeder Vorgang trägt `paperless_id` (Ganzzahl oder `null`) und `paperless_link` (Text oder `null`). Beide Werte stammen aus dem Vorgang selbst, es gibt keine Abfrage bei Paperless. `paperless_link` ist einer der Zustände der Verknüpfung (u. a. `linked`, `linked_by_name`, `pending`, `missing`); `null` heißt „noch nicht betrachtet“, etwa bei laufenden, fehlgeschlagenen oder verworfenen Vorgängen. Die App zeigt „In Paperless ansehen“ nur bei `linked` oder `linked_by_name`, gesetztem `paperless_id` und aktivem Bereich `archive`. Ältere Server liefern die Felder nicht; Clients müssen sie als optional lesen.

**Fehler:**

| HTTP | `error.code` | Grund |
|---|---|---|
| 401 | `not_authenticated` | Sitzung fehlerhaft oder abgelaufen |
| 422 | `invalid_request` | Parameter ungültig (z. B. `limit=abc`) |

#### Detail

```
GET /api/v1/documents/{id}
Authorization: Bearer <token>
```

Antwort (200):

```json
{
  "document": {
    "id": 42,
    "original_filename": "scan_2026-10-12.pdf",
    "status": "done",
    "doc_type": "pdf",
    "total_pages": 5,
    "processed_pages": 5,
    "attempt_count": 1,
    "next_retry_at": null,
    "error_message": null,
    "page_limit_approved": false,
    "created_at": "2026-10-12T10:30:45Z",
    "started_at": "2026-10-12T10:30:50Z",
    "finished_at": "2026-10-12T10:31:15Z",
    "paperless_id": 1234,
    "paperless_link": "linked"
  },
  "events": [
    {
      "id": 100,
      "timestamp": "2026-10-12T10:30:50Z",
      "event_type": "detected",
      "message": "scan_2026-10-12.pdf erkannt"
    },
    {
      "id": 101,
      "timestamp": "2026-10-12T10:30:55Z",
      "event_type": "ocr_chunk",
      "message": "Seiten 1–5 verarbeitet"
    }
  ],
  "page_limit": 1000,
  "retry_max": 3
}
```

**Fehler:**

| HTTP | `error.code` | Grund |
|---|---|---|
| 401 | `not_authenticated` | Sitzung fehlerhaft oder abgelaufen |
| 404 | `not_found` | Vorgang existiert nicht oder ID außerhalb von 1…2⁶³−1 |
| 422 | `invalid_request` | ID nicht ganzzahlig |

#### Freigabe

```
POST /api/v1/documents/{id}/release
Authorization: Bearer <token>
```

Gibt einen angehaltenen Vorgang frei (Status wechselt von `blocked` auf `failed`, um den Fehler zu behalten). Das Original wird in `consume` kopiert, der Vorgang wird protokolliert.

Antwort (200): Das aktualisierte Vorgang-Objekt wie `GET /api/v1/documents/{id}`.

**Fehler:**

| HTTP | `error.code` | Grund |
|---|---|---|
| 401 | `not_authenticated` | Sitzung fehlerhaft oder abgelaufen |
| 404 | `not_found` | Vorgang existiert nicht oder ID außerhalb von 1…2⁶³−1 |
| 409 | `not_blocked` | Vorgang ist nicht angehalten (nicht im Zustand `blocked`) |
| 500 | `discard_failed` | Fehler beim Verschieben des Originals (Dateisystem) |
| 422 | `invalid_request` | ID nicht ganzzahlig |

#### Verwerfen

```
POST /api/v1/documents/{id}/discard
Authorization: Bearer <token>
```

Verwirft einen angehaltenen Vorgang (Status wechselt auf `failed`). Das Original wird in den Fehlerordner verschoben, der Vorgang wird protokolliert.

Antwort (200): Das aktualisierte Vorgang-Objekt wie `GET /api/v1/documents/{id}`.

**Fehler:** Dieselben wie bei `/release`.

### Upload

```
POST /api/v1/upload
Authorization: Bearer <token>
Content-Type: multipart/form-data
```

Request: `files`-Feld mit einer oder mehreren Dateien (UploadFile).

Antwort (200):

```json
{
  "results": [
    {
      "filename": "scan_1.pdf",
      "accepted": true,
      "reason": null,
      "stored_as": "scan_1.pdf"
    },
    {
      "filename": "scan_2.txt",
      "accepted": false,
      "reason": "unsupported_format",
      "stored_as": null
    },
    {
      "filename": "../../../etc/passwd",
      "accepted": false,
      "reason": "unusable_name",
      "stored_as": null
    },
    {
      "filename": "scan_3.pdf",
      "accepted": false,
      "reason": "store_failed",
      "stored_as": null
    }
  ]
}
```

Die Antwort ist **immer** 200, auch wenn einzelne Dateien abgewiesen werden. Jedes Ergebnis trägt:

- `filename`: Der Client-Name der Datei (ggf. gekürzt).
- `accepted`: `true`, wenn die Datei im Eingangsordner abgelegt wurde.
- `reason`: Ablehnung­grund, oder `null` wenn `accepted=true`.
  - `unsupported_format`: Die Datei-Endung wird nicht unterstützt (kein PDF, TIFF, JPG, PNG, etc.).
  - `unusable_name`: Der Name besteht nur aus Pfad-Trennzeichen oder Punkten (`.`, `..`).
  - `store_failed`: Fehler beim Speichern (Schreibfehler, Speicherplatz).
- `stored_as`: Der tatsächliche Dateiname im Eingangsordner, oder `null` wenn abgewiesen.

Eine hochgeladene Datei läuft ab sofort durch die bestehende Verarbeitungs-Pipeline (Watch-Folder, Vorverarbeitung, OCR, Sandwich-PDF). Sie erscheint **nicht sofort** im Dashboard; es können bis zu 2 + 6 = 8 Sekunden vergehen, bis die Datei sichtbar wird (Scan-Intervall + Stabilitätsfenster).

**Fehler:**

| HTTP | `error.code` | Grund |
|---|---|---|
| 400 | `no_files` | Keine Datei in der Anfrage |
| 401 | `not_authenticated` | Sitzung fehlerhaft oder abgelaufen |
| 422 | `invalid_request` | Anfrage-Format ungültig (z. B. kein `multipart/form-data`) |

### Archiv und Paperless-Dokumente

Die Routen dieses Abschnitts verlangen den Bereich `archive`; ohne ihn antworten sie mit 404 `feature_disabled`. Ausnahme: das Original eines Vorgangs (unten). Datumswerte gehen als `YYYY-MM-DD` hinaus, Zeitpunkte als UTC mit `Z`. Alle Routen dieses Abschnitts (außer dem Original) fragen Paperless ab; scheitert die Abfrage, antworten sie mit 502 `paperless_unavailable` (siehe Fehlerformat).

#### Archivliste

```
GET /api/v1/archive?q=<Text>&correspondent=<id>&document_type=<id>&tag=<id>&from=<YYYY-MM-DD>&to=<YYYY-MM-DD>&sort=<Sortierung>&page=<Seite>
Authorization: Bearer <token>
```

**Parameter** (alle optional; ungültige Werte gelten als nicht gesetzt, nicht als Fehler):

- `q`: Volltextsuche in Paperless.
- `correspondent`, `document_type`: Paperless-Kennung des Korrespondenten bzw. Dokumenttyps (ganze Zahl ab 1).
- `tag`: wiederholbar (`tag=3&tag=7`), je Paperless-Kennung eines Tags.
- `from`, `to`: Datum, das genau `YYYY-MM-DD` entspricht und gültig ist.
- `sort`: `-created` (Standard), `created`, `-added`, `title`.
- `page`: Seitennummer; fehlt sie oder ist sie ungültig, gilt Seite 1.

Antwort (200), gekürzt. Werte sind Beispiele:

```json
{
  "rows": [
    {
      "paperless_id": 1234,
      "title": "Beispieltitel",
      "correspondent": "Beispiel GmbH",
      "document_type": "Rechnung",
      "tags": ["Steuer"],
      "document_date": "2026-11-30",
      "lector_document_id": 42
    }
  ],
  "count": 1653,
  "page": 1,
  "total_pages": 34,
  "filters": {
    "q": null,
    "correspondent": null,
    "document_type": null,
    "tag_ids": [],
    "from": null,
    "to": null,
    "sort": "-created"
  }
}
```

`filters` nennt die tatsächlich wirksamen Filter. Der Schlüssel heißt in der Antwort `from` bzw. `to`. `lector_document_id` ist `null`, wenn zu dem Dokument kein Lector-Vorgang existiert.

**Fehler:** 404 `feature_disabled`, 502 `paperless_unavailable`.

#### Stammdaten

```
GET /api/v1/masterdata
Authorization: Bearer <token>
```

Antwort (200): drei Listen mit `{ "id": <Zahl>, "name": "<Text>" }` je Eintrag, nach Name sortiert (ohne Groß-/Kleinschreibung): `correspondents`, `document_types`, `tags`. Die Namen kommen aus dem Zwischenspeicher der Namenslisten von `PaperlessSync`.

**Fehler:** 404 `feature_disabled`, 502 `paperless_unavailable`.

#### Dokumentansicht

```
GET /api/v1/paperless/{paperless_id}
Authorization: Bearer <token>
```

Antwort (200), gekürzt. Werte sind Beispiele:

```json
{
  "paperless_id": 1234,
  "title": "Beispieltitel",
  "correspondent": "Beispiel GmbH",
  "document_type": "Rechnung",
  "created": "2026-11-30",
  "added": "2026-12-01",
  "archive_serial_number": null,
  "page_count": 2,
  "tags": ["Steuer"],
  "custom_fields": [{ "name": "Beispielfeld", "value": "Beispielwert" }],
  "notes": [
    { "id": 7, "text": "Beispielnotiz", "author": "sascha", "created": "2026-12-02T09:00:00Z" }
  ],
  "modified": "<Änderungszeitpunkt aus Paperless>",
  "metadata": {
    "title": "Beispieltitel",
    "created": "2026-11-30",
    "correspondent": "Beispiel GmbH",
    "document_type": "Rechnung",
    "tag_ids": [5],
    "asn": null
  },
  "recipient": { "field_present": true, "options": ["Max Mustermann"], "current": null },
  "invoice_id": null,
  "lector_document_id": 42
}
```

- `modified`: Änderungszeitpunkt aus Paperless. Die App gibt ihn beim Speichern unverändert zurück (Konfliktschutz, siehe PATCH).
- `metadata`: Stand der bearbeitbaren Kernfelder. Er dient beim Speichern als `orig`.
- `recipient`: `field_present` zeigt, ob das Empfängerfeld in Paperless existiert; `options` sind die wählbaren Bezeichnungen.
- `invoice_id`: Kennung der Rechnung in Lector, falls das Dokument eine ist; sonst `null`.

**Fehler:** 404 `not_found` (Meldung „Dokument nicht gefunden.“), 404 `feature_disabled`, 422 `invalid_request` (Kennung kein Ganzzahl), 502 `paperless_unavailable`.

```
GET /api/v1/paperless/{paperless_id}/file
Authorization: Bearer <token>
```

Liefert die Vorschau des Paperless-Dokuments (PDF oder Bild) über Lectors Zugang. Andere Dateitypen werden nie ausgeliefert. Antwort (200): der Inhalt mit dem Content-Type aus Paperless, `Content-Disposition: inline` und dem Dateinamen `dokument-<paperless_id>.<Endung>`; `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy` mit `script-src 'none'`.

**Fehler:** 404 `not_found` (kein Dokument), 415 `unsupported_type` (Typ nicht PDF oder Bild), 404 `feature_disabled`, 502 `paperless_unavailable`.

```
GET /api/v1/documents/{document_id}/original
Authorization: Bearer <token>
```

Liefert das lokale Original eines **Vorgangs** (Kennung aus `/api/v1/documents`). Den Pfad liest Lector aus der Datenbank; das Original muss noch in `processed` oder `error` liegen. PDF und Bilder kommen inline (`Content-Disposition: inline`), alles andere, etwa XML-E-Rechnungen, als Download (`attachment`). Dieser Endpunkt verlangt **keinen** Bereich.

**Fehler:** 404 `not_found` (Meldung „Vorgang nicht gefunden.“), 404 `original_missing` (Meldung „Das Original ist nicht mehr vorhanden.“).

#### Pflege: Metadaten, Notizen, Löschen

Alle Routen dieses Unterabschnitts verlangen den Bereich `archive`. Nach einer gespeicherten Änderung (Metadaten, Notiz oder Löschen) sendet Lector das SSE-Token `pl:<paperless_id>` (siehe Ereignisstrom).

```
PATCH /api/v1/paperless/{paperless_id}
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{
  "modified": "<Wert aus modified der letzten Dokumentansicht>",
  "orig": {
    "title": "Beispieltitel",
    "created": "2026-11-30",
    "correspondent": "Beispiel GmbH",
    "document_type": "Rechnung",
    "tag_ids": [5],
    "asn": null
  },
  "changes": { "title": "Neuer Titel" },
  "confirm_new": false
}
```

- `orig`: der Stand, den die App beim Laden hatte (`metadata` aus der Dokumentansicht). Pflicht sind `title`, `created`, `correspondent`, `document_type`, `tag_ids` und `asn`; fehlt eines, antwortet die Schnittstelle mit 422 `invalid_request` und `details.missing` und ändert nichts.
- `changes`: nur die geänderten Felder. Ein fehlendes Feld bleibt unverändert, `null` leert das Feld.
- Felder: `title`, `created` (`YYYY-MM-DD`), `correspondent`, `document_type`, `tag_ids` (Liste von Kennungen), `new_tags` (Liste von Namen), `asn` (ganze Zahl oder `null`).
- `new_tags` legt Tags nur an, wenn `confirm_new` `true` ist. Ein Tag-Name mit Komma wird abgelehnt (422 `invalid`).
- Unbekannte Felder im Körper führen zu 422 `invalid_request`.

Antwort (200): die Dokumentansicht nach dem Speichern (`PaperlessDocumentOut`, wie oben). Speichert Lector nichts, weil keine Änderung vorlag, bleibt die Antwort ebenso 200.

**Fehler:**

| HTTP | `error.code` | Grund und `details` |
|---|---|---|
| 403 | `paperless_forbidden` | Paperless verweigert die Änderung. |
| 409 | `conflict` | Das Dokument wurde in Paperless inzwischen geändert. `details`: `current` (aktuelle Dokumentansicht), `conflict` (Konfliktangaben), `form` (Stand des Formulars in Lector). |
| 422 | `needs_confirmation` | Die Änderung legt neue Stammdaten an. `details.new_names` nennt die Namen. Die App fragt nach und sendet dann erneut mit `confirm_new: true`. |
| 422 | `invalid` | Ein Feld ist ungültig. `details.fields` nennt die Meldung je Feld, z. B. `{"tags": "Ein Tag-Name darf kein Komma enthalten."}`. |
| 404 | `not_found` | Kein Dokument mit dieser Kennung in Paperless. |
| 422 | `invalid_request` | Körper nicht lesbar oder unbekanntes Feld. |

```
POST /api/v1/paperless/{paperless_id}/notes
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{ "text": "Beispielnotiz" }
```

Antwort (201): die Dokumentansicht mit der neuen Notiz. **Fehler:** 403 `paperless_forbidden`; 422 `invalid` mit `details.fields` (Meldung für das Feld `text`), wenn Lector den Text ablehnt; 404 `not_found`.

```
DELETE /api/v1/paperless/{paperless_id}/notes/{note_id}
Authorization: Bearer <token>
```

Antwort: 204 No Content. **Fehler:** 403 `paperless_forbidden`; 404 `not_found`. Achtung: Eine unbekannte `note_id` außerhalb von 1…2⁶³−1 meldet „Notiz nicht gefunden.“. Gibt Paperless für eine Notiz 404 zurück, meldet die Antwort dagegen „Dokument nicht gefunden.“, weil die Route jede 404-Antwort von Paperless so abbildet.

```
DELETE /api/v1/paperless/{paperless_id}
Authorization: Bearer <token>
```

Verschiebt das Dokument in den Papierkorb von Paperless und räumt Lectors Bezüge zu dem Dokument ab. Antwort: 204 No Content. Ist das Dokument in Paperless schon weg, gilt das ebenfalls als gelöscht (204). **Fehler:** 403 `paperless_forbidden`, 502 `paperless_unavailable`.

### Empfänger

Die Routen dieses Abschnitts verlangen den Bereich `recipients`; der KI-Vorschlag zusätzlich `recipient_suggestions`.

```
GET /api/v1/recipients?q=<Text>&missing=<true|false>&page=<Seite>
Authorization: Bearer <token>
```

- `q`: Suchtext. `missing`: nur Dokumente ohne Empfänger. `page`: ganze Zahl ab 1 (sonst 422 `invalid_request`).

Antwort (200), gekürzt. Werte sind Beispiele:

```json
{
  "rows": [
    {
      "paperless_id": 1234,
      "title": "Beispieltitel",
      "correspondent": "Beispiel GmbH",
      "document_date": "2026-11-30",
      "current_recipient": null,
      "suggestion": { "label": "Max Mustermann", "confidence": 0.92, "reasoning": "Beispieltext", "status": "pending" }
    }
  ],
  "options": ["Max Mustermann"],
  "field_present": true,
  "count": 1,
  "page": 1,
  "total_pages": 1
}
```

`suggestion` ist `null`, wenn zu dem Dokument kein Vorschlag zwischengespeichert ist.

```
PUT /api/v1/paperless/{paperless_id}/recipient
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{ "recipient": "Max Mustermann" }
```

Setzt den Empfänger in Paperless. Ein leerer Text oder `null` entfernt ihn. Antwort (200): `{ "paperless_id": 1234, "recipient": "Max Mustermann" }` (bzw. `"recipient": null`). **Fehler:** 422 `invalid_recipient` (Meldung „Dieser Empfänger ist in Paperless nicht als Auswahl vorhanden.“), wenn die Bezeichnung nicht zu den wählbaren Optionen gehört; 404 `not_found`.

```
POST /api/v1/paperless/{paperless_id}/recipient/suggestion
Authorization: Bearer <token>
```

Fordert einen KI-Vorschlag für den Empfänger an. Ohne Körper. Je nach Sicherheit wendet Lector ihn gleich an, wie in der Weboberfläche. Antwort (200): `{ "suggestion": null }` oder `{ "suggestion": { "label": "...", "confidence": 0.92, "reasoning": "...", "it_probability": null } }`. **Fehler:** 404 `feature_disabled`, 404 `not_found`.

### Rechnungen und SevDesk

Die Rechnungsrouten verlangen den Bereich `invoices`; die SevDesk-Routen (Export, Belegabgleich, Stand, Abruf) zusätzlich `sevdesk`. Ist `sevdesk` abgeschaltet, ist das Feld `sevdesk` in den Rechnungsantworten `null`, und `candidates` im Detail ebenfalls.

#### Rechnungsliste

```
GET /api/v1/invoices?q=<Text>&open=<true|false>&sort=<Spalte>&dir=<asc|desc>&limit=<1-200>&offset=<ab 0>
Authorization: Bearer <token>
```

- `q`: Suchtext, höchstens 200 Zeichen (sonst 422 `invalid_request`).
- `open`: `true` liefert nur Rechnungen, die noch nicht überwiesen sind.
- `zahlart`: `offen` liefert nur Rechnungen „zu überweisen“ (Zahlart Überweisung oder unbekannt, nicht überwiesen). Ohne eigenes `sort` ist die Sortierung Fälligkeit aufsteigend, leere Fälligkeit zuletzt. Der Filter wirkt in SQL vor der Obergrenze, kombinierbar mit `open`. Die Grenze ist `limit` (Standard 200, 1 bis 200); mit `offset` blättern.
- `sort`: `date` (Standard), `title`, `correspondent`, `amount`, `giro`, `sevdesk`, `paid`. Unbekannte Werte gelten als `date`.
- `dir`: `asc` oder `desc` (Standard `desc`; alles außer `asc` gilt als `desc`).
- `limit`: Einträge pro Anfrage (1–200, Standard 200). Wird auf diesen Bereich begrenzt, größere oder kleinere Werte werden nicht abgelehnt.
- `offset`: Startposition (ab 0). Wird auf Werte ≥ 0 begrenzt.

Trefferauswahl und Reihenfolge kommen aus derselben Funktion wie die Übersicht der Weboberfläche (`overview_context`).

Antwort (200), gekürzt. Werte sind Beispiele:

```json
{
  "invoices": [
    {
      "id": 37,
      "paperless_id": 1234,
      "title": "Beispieltitel",
      "correspondent": "Beispiel GmbH",
      "amount": 119.0,
      "currency": "EUR",
      "document_date": "2026-11-30T00:00:00Z",
      "giro_status": "ready",
      "sevdesk_status": "none",
      "paid": false,
      "sevdesk": null
    }
  ],
  "limit": 200,
  "offset": 0,
  "truncated": false
}
```

- `limit`, `offset`, `truncated`: Die Seite umfasst höchstens `limit` Rechnungen ab `offset` und nennt die tatsächlich verwendeten Werte. `truncated` ist genau dann `true`, wenn nach dieser Seite weitere Rechnungen folgen (der Server lädt eine Zeile mehr). Der Filter `open` greift schon vor der Seitengrenze.
- **Blättern:** Die Folgeseite ist `offset = offset + limit`, bis `truncated` `false` ist. Die Sortierung hat als Nachrang die Rechnungs-`id`, daher überschneiden sich Seiten auch bei gleichem Datum nicht. Ohne `limit` und `offset` bleibt der Aufruf wie bisher (erste 200).
- `giro_status`: `none`, `ready`, `edited`, `failed`.
- `payment_method`, `due_date`, `payment_source`: Zahlart (`ueberweisung`, `lastschrift`, `karte_paypal`, `bezahlt`, `unbekannt`), Fälligkeit (ISO-Datum) und Herkunft (`einvoice`, `text`, `manual`, `paperless`). `null`, solange nichts erkannt ist. `payment_hint` steht nur im Detail: der Textausschnitt, aus dem die Zahlart erkannt wurde. Fremdtext, nur anzeigen. Erläuterung: [paperless-integration/zahlart.md](paperless-integration/zahlart.md).
- `sevdesk_status`: `none`, `queued`, `exporting`, `exported`, `failed`, `uncertain`, `review`, `dismissed`.
- `sevdesk` (nur bei aktivem SevDesk): `context` (`bucket`: `it`, `unsure`, `not_it` oder `unknown`; `confidence`, `source`, `detail`), `match` (`state`, `voucher_id`, `score`), `blockers` (`hard`, `reasons`).
- `match.state`: `unavailable`, `in_sevdesk`, `missing_in_sevdesk`, `possible_duplicate`, `no_amount`, `no_match`.

**Fehler:** 404 `feature_disabled`, 422 `invalid_request`.

#### Rechnungsdetail

```
GET /api/v1/invoices/{invoice_id}
Authorization: Bearer <token>
```

Antwort (200): alle Felder der Liste plus `creditor_name`, `iban`, `bic`, `purpose`, `epc_payload`, `sevdesk_voucher_id`, `review_reason`, `error_message` und `candidates`.

- `epc_payload`: EPC-Text des GiroCodes. Er ist nur gesetzt, wenn die IBAN gültig ist, ein Empfängername und ein Betrag vorliegen; sonst `null`.
- `candidates` (nur bei aktivem SevDesk): offene ähnliche Belege mit `voucher_id`, `date`, `supplier`, `amount`, `currency`, `score`, `url`. Sind Beleg-Angaben nicht mehr im Abzug, sind sie `null`.

**Fehler:** 404 `not_found` (Meldung „Rechnung nicht gefunden.“), 404 `feature_disabled`.

#### Zahldaten korrigieren

```
PUT /api/v1/invoices/{invoice_id}/payment
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{
  "creditor_name": "Beispiel GmbH",
  "iban": "DE00000000000000000000",
  "bic": null,
  "amount": 119.0,
  "purpose": "Beispielzweck"
}
```

Felder: `creditor_name`, `iban`, `bic`, `purpose` (Text), `amount` (endliche Zahl, auf zwei Nachkommastellen gerundet). Fehlende oder leere Felder werden gelöscht. Eine ungültige IBAN speichert Lector trotzdem; der GiroCode-Stand wird dann `failed` und `epc_payload` ist `null`. Antwort (200): das Rechnungsdetail. **Fehler:** 404 `not_found`, 422 `invalid_request` (z. B. `amount` nicht endlich).

Die IBAN im Beispiel ist ein Platzhalter.

#### Zahlart korrigieren

```
PUT /api/v1/invoices/{invoice_id}/payment-method
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{
  "payment_method": "lastschrift",
  "due_date": "2027-01-15"
}
```

Felder: `payment_method` (Pflicht; `ueberweisung`, `lastschrift`, `karte_paypal`, `bezahlt` oder `unbekannt`). `due_date` ist ein ISO-Datum oder `null`; `null` oder ein fehlendes Feld löscht die Fälligkeit.

Zuerst schreibt Lector Zahlart und Fälligkeit nach Paperless, dann speichert es lokal mit Herkunft `manual`. Antwort (200): das Rechnungsdetail.

**Fehler:** 404 `not_found` (Rechnung nicht gefunden), 422 `invalid_request` (ungültige Zahlart oder ungültiges Datum), 409 `payment_field_missing` (Feld oder Option fehlt in Paperless oder ist nicht auflösbar; lokal nichts geändert), 502 `paperless_unavailable` (Paperless nicht erreichbar; lokal nichts geändert). Fachlich wie in der Weboberfläche, siehe [paperless-integration/zahlart.md](paperless-integration/zahlart.md#korrektur-von-hand).

#### Überwiesen

```
PUT /api/v1/invoices/{invoice_id}/paid
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{ "paid": true }
```

Setzt oder nimmt den Status „überwiesen“ zurück; der Rückschrieb nach Paperless erfolgt wie in der Weboberfläche. Antwort (200): das Rechnungsdetail. **Fehler:** 404 `not_found`.

#### Export nach SevDesk

```
POST /api/v1/invoices/{invoice_id}/export
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{ "confirm": false }
```

Exportiert die Rechnung als Beleg nach SevDesk. Der Ausgang ist **kein** Fehler der Schnittstelle: Auch Sperre, Rückfrage oder Fehlschlag antworten mit 200.

```json
{
  "outcome": {
    "status": "needs_confirmation",
    "message": "Beispieltext",
    "reasons": ["Beispielgrund"],
    "voucher_id": null
  },
  "invoice": { "...": "Rechnungsdetail wie oben" }
}
```

- `outcome.status`: `exported` (Beleg angelegt), `blocked` (harte Sperre, nichts geändert), `needs_confirmation` (Rückfragegründe; ohne `confirm: true` geschieht nichts), `failed` (eindeutig fehlgeschlagen, erneut exportierbar), `uncertain` (Ausgang unklar, nicht automatisch erneut exportieren), `skipped` (nichts getan).
- Bei `needs_confirmation` fragt die App nach und sendet die Anfrage mit `confirm: true` erneut.

**Fehler:** 404 `not_found` (unbekannte Rechnung), 404 `feature_disabled`.

#### Belegabgleich

```
PUT /api/v1/invoices/{invoice_id}/matches/{voucher_id}
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{ "decision": "confirm" }
```

`decision` ist `confirm` (bestätigt den Treffer) oder `reject` (verwirft ihn). Die Folgen entsprechen der Weboberfläche (`decide_voucher_match`). Eine wiederholte gleiche Entscheidung ist erlaubt. Antwort (200): das Rechnungsdetail. **Fehler:** 404 `match_not_open` (Meldung „Für diesen Beleg gibt es keinen offenen Treffer.“), wenn zu dieser Rechnung kein offener ähnlicher Treffer mit dieser `voucher_id` gehört; 404 `not_found`; 422 `invalid_request` (andere `decision`-Werte).

#### SevDesk-Stand und Abruf

```
GET /api/v1/sevdesk/status
POST /api/v1/sevdesk/refresh
Authorization: Bearer <token>
```

`GET` antwortet mit dem Stand des letzten Belegabzugs: `last_success_at`, `last_error`, `last_error_at` (UTC mit `Z` oder `null`).

`POST` ruft den Belegabzug aus SevDesk neu ab und antwortet mit demselben Stand plus `ok`. `ok` ist `false`, wenn der Abruf scheiterte; der Fehler steht dann in `last_error`. Der Aufruf wirft nicht, sondern meldet den Fehler über `ok` und den Stand.

**Fehler:** 404 `feature_disabled`.

### Ereignisstrom (Server-Sent Events)

```
GET /events
Authorization: Bearer <token>
Accept: text/event-stream
```

Dieser Endpunkt ist **nicht** unter `/api/`. Er sendet Echtzeitaktualisierungen über Server-Sent Events (SSE). Die Schnittstelle kann ihn über den Zugangsschlüssel nutzen wie über das Cookie.

**Datenformat:**

```
data: doc:42
data: inv:37
data: rec:10
data: batch:1
data: pl:1234
: keepalive
```

Präfixe:
- `doc:<id>`: Ein Vorgang wurde aktualisiert (Status, Fehler, Ereignisse).
- `inv:<id>`: Eine Rechnung wurde synchronisiert (Paperless-Integration).
- `rec:<id>`: Ein Empfänger-Status änderte sich.
- `batch:<id>`: Der Batch-Fortschritt für KI-Empfänger-Vorschläge änderte sich.
- `pl:<id>`: Ein Paperless-Dokument wurde über Lector geändert: Metadaten gespeichert, Notiz angelegt oder gelöscht, Dokument in den Papierkorb verschoben. `<id>` ist die Paperless-Kennung (nicht die Lector-Kennung). Das Token entsteht in `Repository.notify_paperless()`, aufgerufen von `PaperlessSync` nach diesen vier Vorgängen. Ausgelöst wird es nicht bei Empfänger-Änderungen. Der Strom liefert keine Daten: Die App lädt die Dokumentansicht neu (`GET /api/v1/paperless/{paperless_id}`).
- Keepalive (`: keepalive`) alle 15 Sekunden (hält die Verbindung offen).

Die App sollte nach Erhalt einer `doc:`-Nachricht die Vorgang-Details (`GET /api/v1/documents/{id}`) abrufen, um die neuesten Daten zu bekommen.

**Fehler bei Sitzungsablauf:** Die Verbindung wird beendet, wenn die Sitzung abläuft. Der Client erhält kein Fehler-Event, sondern einen `onerror` der EventSource.

## Zugangsschlüssel (Authentifizierung über Bearer-Token)

Ein Zugangsschlüssel ist eine signierte Variante der Sitzungskennung (`sid`). Im Gegensatz zum Cookie trägt er keine Session-Laufzeit — über Gültigkeit entscheidet allein die Zeile in der Tabelle `web_sessions`.

### Aufbau

```
token = TimestampSigner(session_secret, salt="lector-app-token").sign(sid)
```

Der Schlüssel wird bei der Anmeldung (`POST /api/v1/login/exchange`) erzeugt und ist ein BASE64-kodierter String.

### Gültigkeit

- **Signatur:** Mit dem Sitzungsgeheimnis (`LECTOR_SECRET_KEY` oder Datei `session.key`) signiert. Ein falsches Geheimnis invalidiert alle Schlüssel.
- **Datenbank-Zeile:** Die `sid` muss in der Tabelle `web_sessions` existieren.
- **Leerlauf:** höchstens 30 Tage seit letzter Nutzung. Mit jedem Request wird `last_seen_at` fortgeschrieben (gedrosselt auf einmal pro Minute).
- **Höchstdauer:** höchstens 90 Tage seit der Anmeldung, auch bei Nutzung.

**Wichtig:** Der Schlüssel wird nie erneuert. Die App sendet denselben Schlüssel mit jedem Request.

### Verwendung

In jeden Request den Header mitgeben:

```
Authorization: Bearer <token>
```

Die Middleware (`AuthMiddleware` in `app/auth.py`) prüft den Header:

1. Ist `Authorization: Bearer` vorhanden, wird die Sitzung allein daraus geladen.
2. Cookie und Formulare werden ignoriert.
3. Es gibt keinen Rückfall auf ein Cookie, auch wenn der Schlüssel ungültig ist.
4. Herkunftsprüfung entfällt (keine CORS, kein Browser-Same-Site-Zugriff möglich).
5. Kein `Set-Cookie` wird gesetzt.

### Abmelden einer Sitzung

`POST /api/v1/logout` löscht die Zeile mit dieser `sid` aus `web_sessions`. Der Schlüssel ist danach ungültig. Andere Sitzungen derselben Person bleiben bestehen.

### Geheimniswechsel

Ein Wechsel des Geheimnisses (ENV `LECTOR_SECRET_KEY` oder Löschen der Datei `session.key` und Neustart) invalidiert alle Schlüssel sofort, wie die Spec verlangt.

## Fehlerformat

Jeder Fehler der Schnittstelle hat die Form:

```json
{
  "error": {
    "code": "code_identifier",
    "message": "Lesbare Meldung auf Deutsch"
  }
}
```

Der `code` ist für die Logik der App da (um auf verschiedene Fehler unterschiedlich zu reagieren). Die `message` ist für die Anzeige an den Nutzer gedacht. Die Meldung ist ein Klartext, kein Fehler-Code.

**Optionales Feld `details`:** Einige Fehler tragen ein `details`-Objekt mit maschinenlesbaren Zusatzangaben. Ohne `details` fehlt der Schlüssel.

- `conflict` (409): `details.current` (aktuelle Dokumentansicht), `details.conflict` (Konfliktangaben), `details.form` (Formularstand in Lector).
- `needs_confirmation` (422): `details.new_names` (Namen, die neu angelegt würden).
- `invalid` (422): `details.fields` (Meldung je Feld).

**Alle möglichen Codes:**

| `error.code` | HTTP | Bedeutung |
|---|---|---|
| `invalid_credentials` | 401 | Einlösung des Einmalcodes fehlgeschlagen (nur bei `oidc`) |
| `not_authenticated` | 401 | Sitzung fehlerhaft oder abgelaufen |
| `paperless_forbidden` | 403 | Paperless verweigert die Änderung |
| `not_found` | 404 | Vorgang, Rechnung, Dokument, Notiz oder Original nicht gefunden; Kennung außerhalb von 1…2⁶³−1 |
| `feature_disabled` | 404 | Bereich in dieser Installation nicht eingerichtet |
| `original_missing` | 404 | Lokales Original nicht mehr vorhanden |
| `match_not_open` | 404 | Kein offener ähnlicher Treffer für diesen Beleg |
| `not_blocked` | 409 | Vorgang ist nicht angehalten |
| `conflict` | 409 | Dokument in Paperless inzwischen geändert |
| `needs_confirmation` | 422 | Neue Stammdaten brauchen Bestätigung (`confirm_new`) |
| `invalid` | 422 | Feldfehler bei Metadaten oder Notiz (`details.fields`) |
| `invalid_recipient` | 422 | Empfänger nicht als Auswahl in Paperless vorhanden |
| `invalid_request` | 422 | Parameter oder Körper ungültig; bei der Plattform-Anmeldung auch 400 und 415 (kein JSON) |
| `unsupported_type` | 415 | Dateityp wird nicht ausgeliefert |
| `no_files` | 400 | Keine Datei im Upload |
| `discard_failed` | 500 | Original ließ sich nicht in den Fehlerordner verschieben |
| `internal_error` | 500 | Unerwarteter Fehler (wird protokolliert) |
| `paperless_unavailable` | 502 | Paperless ist nicht erreichbar oder antwortet mit einem Fehler (siehe unten) |



**Validierungsfehler:** Anfragen unter `/api/` mit ungültigen Parametern oder Typen erhalten 422 mit `error.code = "invalid_request"`. Dies ersetzt FastAPIs Standard-Validierungsantwort.

### Paperless nicht erreichbar

Schlägt ein Aufruf an Paperless fehl (Verbindungsfehler, Zeitüberschreitung oder eine Antwort mit Fehlerstatus), antwortet die Schnittstelle unter `/api/` mit 502 `paperless_unavailable` (Meldung „Paperless ist derzeit nicht erreichbar.“). Das regelt der Ausnahmehandler für `httpx.HTTPError` in `app/main.py`. Ausnahmen in den Paperless-Routen: Eine 404-Antwort von Paperless wird als `not_found` gemeldet, bei Schreibaktionen eine 403-Antwort als `paperless_forbidden`.

Unerwartete Fehler unter `/api/` werden als JSON-500 `internal_error` geliefert (`app/api.py`); andere Pfade behalten die Standardantwort.

## Sicherheit & Architektur

### Keine Herkunftsprüfung für Bearer-Token

Anfragen mit `Authorization: Bearer` sind von der Herkunftsprüfung ausgenommen. Das ist sicher, weil:

- **Kein CORS:** Der Dienst erteilt keine `Access-Control-Allow-*`-Header.
- **Browser-Einschränkung:** Ein Browser darf einen selbst gesetzten `Authorization`-Header an eine fremde Herkunft nur nach erfolgreichem CORS-Preflight senden. Der Dienst verweigert diesen Preflight.
- **Tool:** Ein Command-Line-Tool (wie `curl`) hat ohnehin keine Herkunft.

### Drosselung

Lector prüft keine Passwörter und kennt daher keine Fehlversuch-Drosselung. Gebremst wird nur der Beginn der App-Anmeldung (`GET /api/v1/login/start`): höchstens 10 Starts je Client-IP in 10 Minuten, danach Rückkehr mit `error=throttled` (siehe [plattform-anmeldung.md](plattform-anmeldung.md)).

### Maskierung von NAS-Pfaden in der Ausgabe

Die Freitexte von **Vorgängen** (`error_message`, Verlaufsmeldungen) werden vor der Rückgabe gefiltert:

- Absolute Pfade unter den konfigurierten Ordnern (Eingang, consume, processed, error, Datenbankverzeichnis) werden durch den bloßen Dateinamen ersetzt.
- Dies dient dem Datenschutz: Die App lernt nicht die Verzeichnisstruktur des NAS kennen.
- Die gespeicherten Werte in der Datenbank bleiben unverändert; die Maskierung erfolgt nur bei der Ausgabe.
- Für Rechnungen findet keine Maskierung statt: `error_message` und `review_reason` im Rechnungsdetail gehen unverändert hinaus, wie die Weboberfläche sie demselben angemeldeten Nutzer zeigt. Sie stammen aus SevDesk- und Paperless-Antworten, nicht aus Dateipfaden des NAS.

**Beispiel:**

- Original in DB: `"Datei /data/lector/processed/scan.pdf konnte nicht gefunden werden"`
- Ausgabe in API: `"Datei scan.pdf konnte nicht gefunden werden"`

### Schutz der Einlösung

`POST /api/v1/login/exchange` verlangt `Content-Type: application/json`. Ein HTML-Formular kann diesen Content-Type nicht ohne CORS-Preflight senden. Zusätzlich ist der Einmalcode kurzlebig und an die beginnende App gebunden, sodass ein Angreifer von einer anderen Website aus keine Anmeldung unterschieben kann.

## Begrenzungen

### `limit` und `offset` bei Vorgangslisten

- `limit` wird auf 1 bis 200 begrenzt (nicht abgelehnt). Standard: 200.
- `offset` wird auf Werte ≥ 0 begrenzt.
- Kennungen (`id`) außerhalb von 1…2⁶³−1 führen zu 404 (`not_found`), ohne die Datenbank zu fragen (SQLite würde mit OverflowError abbrechen).

### Zeitpunkte

Alle `timestamp`, `created_at`, `started_at`, `finished_at`, `next_retry_at` sind ISO 8601 in UTC mit `Z`-Suffix, z. B. `"2026-10-12T10:30:45Z"`. Die Datenbank speichert UTC ohne Zonenangabe; die Schnittstelle markiert dies explizit.

## Proxy-Einrichtung

Der Ereignisstrom `/events` muss **ungepuffert** fließen. Manche Reverse-Proxies (z. B. nginx) puffern Text-Streams standardmäßig. Das muss deaktiviert werden:

**nginx:**

```
location / {
  proxy_pass http://lector:8001;
  proxy_buffering off;       # SSE ungepuffert
  proxy_http_version 1.1;
  proxy_set_header Connection "upgrade";
  proxy_set_header Host $host;
  proxy_set_header X-Forwarded-Proto $scheme;
  proxy_set_header X-Forwarded-For $remote_addr;  # ersetzen, nicht anhängen
}
```

Der Proxy muss den `Authorization`-Header durchreichen und ihn nicht selbst interpretieren.

## Warnung: Betrieb im Modus `AUTH_MODE=none`

Im Modus `AUTH_MODE=none` (Standard für LAN-Betrieb) sind **auch die Schnittstellen-Routen vollständig offen**:

- `/api/info` antwortet mit `"auth_mode": "none"`.
- Die Anmelde- und Abmelde-Routen (`/api/v1/login/*`, `/api/v1/logout`) existieren nicht (404).
- Alle übrigen Routen sind ohne Token erreichbar.

**Niemals öffentlich so betreiben.** Dieser Modus ist nur für private Netzwerke gedacht, in denen alle Nutzer vertraut werden. Für einen öffentlichen Betrieb muss `AUTH_MODE=oidc` gesetzt sein.

## Bekannte Grenzen

### Session-ID im Klartext in der Datenbank

Die `sid` wird in der Tabelle `web_sessions` im Klartext gespeichert. Das ist dieselbe Situation wie beim Cookie-Wert. Ein Abgriff der Datenbank verrät alle aktiven Sitzungen. Eine zufällige, undurchsichtige ID mit Hashing wäre etwas robuster, würde aber eine Migration erzwingen und schützt nicht mehr als die heutigen Cookie-Sitzungen.

### Keine gezielte Geräteabmeldung

Es gibt keine Möglichkeit, einzelne Geräte einer Person aus der Weboberfläche heraus abzumelden. Eine Sitzung ist eine Zeile in `web_sessions` wie jede andere. Um alle Geräte abzumelden, muss das Sitzungsgeheimnis gewechselt werden.

### Keine Erneuerung des Zugangsschlüssels

Der Schlüssel wird nach der Anmeldung nie erneuert. Über Gültigkeit entscheidet allein `web_sessions`. Das ist eine bewusste Vereinfachung: Die App muss keinen Refresh-Ablauf implementieren.

## Code-Orte

| Datei | Rolle |
|---|---|
| `app/api.py` | Router, Endpunkte, Ausgabemodelle (`DocumentOut`, `EventOut`, etc.), Fehlerbehandlung, Pfad-Maskierung. |
| `app/api.py` (`login_start`, `login_exchange`), `app/oidc_flow.py` | Vermittelte Plattform-Anmeldung der App (Modus `oidc`): begonnene Anmeldungen und Einmalcodes im Speicher. |
| `app/auth.py` | `sign_app_token()` (Schlüssel erzeugen), `load_app_session()` (Schlüssel prüfen), `bearer_token()` (Header parsen), `AuthMiddleware` (Weiche für Bearer-Token, Herkunftsprüfung). |
| `app/main.py` | `authenticate()` (gemeinsamer Anmeldekern für Formular und Schnittstelle), `accept_uploads()` (gemeinsamer Upload-Kern), `UploadOutcome` (Rückmeldung je Datei). |
| `app/api_paperless.py` | Archiv, Stammdaten, Dokumentansicht, Vorschau, Original-Route, Pflege (Metadaten, Notizen, Löschen), Empfänger. |
| `app/api_invoices.py` | Rechnungsliste und -detail, Zahldaten, „überwiesen“, SevDesk-Export, Belegabgleich, SevDesk-Stand. |
| `app/dateiauslieferung.py` | Schutzlogik für Vorschauen (Typ-Whitelist, Header) und Auffinden des lokalen Originals; von Web und Schnittstelle genutzt. |
| `app/repository.py` | `notify_paperless()`: SSE-Token `pl:<id>`. |
| `tests/test_api.py` | Tests für Endpunkte, Fehlerformat, Zeitangaben, Bearer-Token, Pfad-Maskierung, Upload-Ergebnisse. |
| `tests/test_api_grundlagen.py`, `tests/test_api_paperless.py`, `tests/test_api_invoices.py` | Tests der Funktionsauskunft und Fehlerabbildung sowie der Paperless- bzw. Rechnungsendpunkte. |

## Abhängigkeiten

- `itsdangerous` (Signierung des Zugangsschlüssels, Teil von `pyproject.toml`).
