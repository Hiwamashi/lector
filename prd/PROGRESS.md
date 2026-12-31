# Entwicklungsfortschritt — Lector

> Fortlaufend gepflegter Stand der MVP-Umsetzung (siehe `PRD_Lector.md`).
> Legende: ✅ umgesetzt · 🚧 in Arbeit · ⬜ offen

**Stand:** 2026-12-30

## Getroffene Entscheidungen (vormals offene Fragen)

1. **Watch-Folder-Vollständigkeit:** kombiniert — Rename aus `.tmp`/`.part`/`.crdownload` bevorzugt, Größenstabilität über N Sekunden als Fallback.
2. **Bereits durchsuchbare PDFs:** Es laufen **immer** alle PDFs durch Document AI (einheitliches Ergebnis).
3. **Document-AI-Throttling:** seitenbasiertes Rate-Limit im Worker (`DOCAI_MAX_PAGES_PER_MINUTE`).

## MVP-Features

| Feature | Status |
|---|---|
| Projektgerüst, ENV-Config | ✅ |
| SQLite-Historie (`documents`, `document_events`) | ✅ |
| Watch-Folder + Vollständigkeitsprüfung | ✅ |
| Serielle Verarbeitungs-Queue / Worker | ✅ |
| Format-Erkennung & Routing | ✅ |
| E-Rechnungs-Bypass (deterministisch) | ✅ |
| Bildvorverarbeitung (Kontrast für die OCR-Eingabe; keine Drehung durch Lector, Orientierung via Document AI) | ✅ |
| OCR-Adapter-Interface | ✅ |
| Document-AI-Adapter (Region eu) | ✅ |
| Chunking ≤15 Seiten | ✅ |
| Sandwich-PDF (Bild + Textlayer) | ✅ |
| Ablage nach consume (UID/GID 1000) | ✅ |
| Datei-Lifecycle (processed/error) | ✅ |
| Auto-Retry (15 min, max 3) | ✅ |
| Retention-Job (30 Tage) | ✅ |
| Web-UI Dashboard + Historie + Detail | ✅ |
| Live-Updates via SSE | ✅ |
| Docker / Compose-Integration | ✅ |

**MVP vollständig umgesetzt.** `ruff` sauber, Docker-Image baut und startet.
Feature-Doku unter `feature-documentation/`.

## Zusatz-Feature: Paperless-Integration (GiroCode & SevDesk) — entkoppelt

Unabhängig vom OCR-Veredelungspfad. Lector liest Rechnungen über den Paperless-Dokumententyp,
erzeugt GiroCodes und exportiert getaggte Belege nach SevDesk; Status wird ans Paperless-
Dokument zurückgeschrieben. Standardmäßig deaktiviert (`FEATURE_PAPERLESS_SYNC=false`).

| Feature | Status |
|---|---|
| Paperless-REST-Client (lesen/zurückschreiben, `app/paperless.py`) | ✅ |
| GiroCode-Extraktion E-Rechnung (UBL/CII) + OCR-Heuristik (`app/girocode.py`) | ✅ |
| EPC069-12-QR-Erzeugung (segno, SVG) | ✅ |
| SevDesk-Beleg-Upload (`app/sevdesk.py`) | ✅ |
| Periodischer Sync + UI-Aktionen (`app/paperless_sync.py`, Worker-Loop) | ✅ |
| Neue Tabellen `paperless_invoices` / `invoice_events` | ✅ |
| Rückschrieb: Custom Fields + Tags + Notiz (Auto-Anlage) | ✅ |
| Web-UI „Rechnungen" + GiroCode-Anzeige + Aktionen + SSE | ✅ |
| Rechnungs-UI: Dokumentdatum, sortierbare Spalten, Dokumentvorschau/-Sprung | ✅ |
| Empfänger-Zuordnung pro Dokument (Paperless select-Feld, `/empfaenger`) | ✅ |
| KI-Empfänger-Vorschlag (Anthropic, `app/recipient_llm.py`) — einzeln + Batch, Auto-Apply | ✅ |
| Tabelle `document_recipients` (KI-Vorschlag-Cache) | ✅ |
| Batch-Lauf: Menge wählbar, Retry mit Backoff, Fortschritt + Abbruch | ✅ |

146 Tests grün. `ruff` sauber.

**Fix-Runde Fortschrittsanzeige (2026-09-18):** Der Zähler stand still und der
Fortschrittsbalken fehlte. Ursache war **nicht** die Live-Logik, sondern das Ausliefern der
statischen Dateien: `/static/app.css` und `/static/app.js` gingen ohne `Cache-Control` und
ohne Versionsangabe raus, Browser cachten heuristisch und revalidierten nicht — frisches
HTML traf auf altes CSS/JS, und mehrere vorangegangene Fixes an `app.js` sind nie im Browser
angekommen. `base.html` bindet die Dateien jetzt über `static_url()` mit Inhalts-Fingerabdruck
ein. Ergänzend hängt der Fortschritt nicht mehr allein an SSE: solange ein Lauf läuft
(`data-batch-running`), fragt `app.js` alle 2 s von sich aus nach — gepufferte
`text/event-stream`-Verbindungen hinter einem Reverse Proxy wirken sonst gesund, während
nichts mehr ankommt. Die Pause liegt dabei **zwischen** den Zyklen: Ein festes
`setInterval` ließe bei Antwortzeiten oberhalb der Pause jeden Zyklus vom nächsten
überholen, der Veralterungsschutz verwürfe dann jede Antwort — die Anzeige stünde dauerhaft
still. Und jeder Fragment-Request hat eine Frist von 15 s: `fetch` bricht von sich aus nie
ab, ein hängender Request hielte den Takt sonst für immer an. Beides im Review gefunden,
beides mit Regressionstest belegt (Gegenprobe gegen die jeweils fehlerhafte Fassung
durchgeführt).
Der Balken zeigt jetzt die drei Ausgänge (verarbeitet / übersprungen / fehlgeschlagen) als
farbige Segmente mit Legende und einem Puls an der Füllkante als Lebenszeichen.

(Fix-Runde nach Schlussreview: leeres/unlesbares Mengenfeld
fällt auf die Vorbelegung statt auf das Maximum zurück, Start-Button bleibt bei einem
Paperless-Aussetzer nutzbar, SSE-Drossel greift auch über den Einzel-`rec:<id>`-Pfad,
Ausnahmen vor der Dokumentschleife und der leere Empfänger-Feld-Fall setzen `aborted_reason`
statt wortlos zu enden, Anzeige benennt „ohne gesetzten Empfänger" statt eine 1:1-Deckung mit
der Arbeitsmenge zu suggerieren, Batch-Task wird beim Shutdown abgebrochen statt auf der
geschlossenen DB-Verbindung weiterzulaufen, `retry-after` ist auf 60 s gedeckelt, übersprungene
Dokumente zählen sichtbar und der offene Rest berücksichtigt auch abgebrochene Läufe.)
Feature-Doku unter `feature-documentation/paperless-integration/`
(neu: `rechnungs-ui.md`, `empfaenger-zuordnung.md`).
Empfänger-Feature **live gegen die Paperless-Instanz verifiziert**: select-Feld-Auflösung,
`custom_field_query`-Filter „ohne Empfänger" (1504 Dok.), Setzen/Leeren des Feldes (reversibel)
und KI-Vorschlag (korrekte Zuordnung bzw. „unbekannt") end-to-end getestet. Dokumentdatum (`created`) und Vorschau-Endpoint
(`/preview/`, liefert `application/pdf` mit `X-Frame-Options: SAMEORIGIN`) gegen die
Live-Paperless-Instanz verifiziert — daher wird die Vorschau über einen Lector-Proxy
ausgeliefert.

**End-to-End live verifiziert (2026-09-18):** gegen die echte Paperless-Instanz
(Token/URL/Dokumententyp-Name) und gegen ein echtes SevDesk-Konto (API-Token,
Systemversion 2.0 für E-Rechnungs-Belege).

> **Einschränkung (2026-09-28):** Für SevDesk galt das nur bis `uploadTempFile`.
> `saveVoucher` wurde nie erfolgreich durchlaufen — siehe „Korrektur des SevDesk-Payloads"
> weiter unten.

## Zusatz-Feature: Image-Deployment über Scaleway Container Registry

Das Image wird nicht mehr auf dem NAS gebaut, sondern als Multi-Arch-Image
(amd64 + arm64) aus `rg.nl-ams.scw.cloud/krinke-dockersolutions` gezogen. Build
und Push laufen auf dem Entwicklungsrechner, der Rollout aufs NAS bleibt ein
getrennter manueller Schritt.

> **Abgelöst (2026-11-01):** Build und Push laufen jetzt in GitHub Actions, das Push-Skript ist
> entfernt — siehe Abschnitt „CI-Image-Auslieferung“ unten. Die Tabelle beschreibt den Stand vom
> September.

| Feature | Status |
|---|---|
| Push-Skript Multi-Arch amd64+arm64 als Manifest-Liste (`scripts/push-image.sh`) | ✅ |
| Tags `latest` + `git-<sha>`, Index nach dem Push verifiziert | ✅ |
| Gate: kein Push ohne Registry-Login | ✅ |
| Gate: kein Push aus schmutzigem Worktree (SHA-Tags reproduzierbar) | ✅ |
| Compose auf Registry-Image umgestellt, `build:` deaktiviert + Regressionstest | ✅ |
| arm64-Lauffähigkeit lokal belegt (Container gestartet, HTTP-Antwort) | ✅ |
| Rollout auf dem NAS (`compose pull` + `up -d`) | ✅ vom Anwender durchgeführt (2026-09-18) |

## Im Betrieb verifiziert (2026-09-18)

Alle zuvor offenen Verifikationspunkte sind vom Anwender geschlossen:

- **End-to-End mit echtem Document AI:** Der OCR-Weg läuft mit echten GCP-Credentials
  (`GCP_PROJECT_ID`, `DOCAI_PROCESSOR_ID`, Service-Account-JSON) — nicht mehr nur
  Fake-Adapter und E-Rechnungs-Bypass.
- **Registry-Deployment:** `docker compose pull lector && docker compose up -d lector`
  auf dem NAS (`Teams/Docker/paperless-ngx-stack`) ausgeführt, Dienst auf Port 8001 erreichbar.
- **Paperless & SevDesk:** Sync und Beleg-Upload gegen die produktiven Konten bestätigt.
  *(Nachtrag 2026-09-28: der SevDesk-Teil betraf den Temp-Upload; die Beleganlage schlug
  fehl — siehe „Korrektur des SevDesk-Payloads".)*

## Zusatz-Feature: UI-Politur (2026-09-19)

Bewusst kein Redesign: Layout, Navigation, Informationsarchitektur, Routen und der
Akzentfarbton bleiben unveraendert. Ergaenzt wurde, was gefehlt hat.

- **Dunkel-Modus** ueber `@media (prefers-color-scheme: dark)`, ausschliesslich als
  Tokenblock. Kein Umschalter, keine ENV-Variable — die Systemeinstellung entscheidet.
  Zwei neue Token: `--surface-alt` (vorher als `#fafbfc` fest verdrahtet) und
  `--on-accent` (Weiss auf hellem Akzent waere im Dunkeln unlesbar gewesen, 2.4:1).
  Kontraste geprueft, alle ueber WCAG AA.
- **Aufleuchten geaenderter Zeilen:** Jede Listenzeile traegt `data-row-id` und `data-rev`;
  `app.js` vergleicht die Signaturen vor und nach dem Fragment-Tausch und markiert nur
  tatsaechlich geaenderte oder neue Zeilen. Vorher aktualisierte sich die Liste unbemerkt.
- **Fortschrittsbalken in der Listenzeile**, bewusst nur bei `status = processing` —
  dieselbe Ueberlegung wie bei der Batch-Karte: Bewegung soll etwas bedeuten.
- **Aktive Statuskachel** (`aria-current`), **`:focus-visible`** fuer Tastaturbedienung,
  **`:active`**-Rueckmeldung auf Schaltflaechen, **Leerzustaende mit Hinweis** statt
  einer blossen Feststellung.
- **Nebenbei behoben:** Der Zeitstempel im Verlauf der Detailansicht lief als einziger
  ohne `| fmt_dt` und stand roh da.

Tests: 155 gruen. Neu abgedeckt sind das Zeilen-Aufleuchten (vier Faelle im
Node-Harness, u. a. dass eine nur verschobene Zeile NICHT aufleuchtet) sowie
Fortschrittsbalken und Zeilensignatur im Web-Test.

## Zusatz-Feature: Recovery unterbrochener Verarbeitung (2026-09-20)

Die erste der acht benannten Lücken in `baseline-specs-kernpipeline` ist geschlossen:
**Nach einem Prozessabbruch bleibt kein Vorgang dauerhaft in `processing` zurück.**

Der Dienst löst beim Start jeden Vorgang auf, der im Zustand `processing` hängen geblieben ist.
Für die Auflösung werden zwei Tatsachen herangezogen, die bereits in der Datenbank stehen: wo
das Original liegt (Eingang, verarbeitet oder nirgends) und ob ein Ablageort vermerkt ist.
Dies führt zu einer Entscheidungstabelle (D1), die Abschluss, Neuversuch oder endgültiges
Scheitern bestimmt — nicht der Ausgabeordner allein. Ein Grenzfall (D2), in dem nicht
eindeutig bestimmbar ist, ob die Ablage bereits stattfand, hat zwei Ausgänge: Findet die
Stichprobe im Ausgabeordner eine namentlich passende, nach Vorgangsbeginn veränderte Datei,
wird der Vorgang als gescheitert aufgelöst und das Original in den Fehlerordner verschoben
(sonst würde der Watcher es erneut aufnehmen und eine Doppelablage erzeugen); ohne Treffer
wird der Vorgang neu eingereiht. Die Fehlerkosten sind asymmetrisch (sichtbarer Fehler
reversibel, Doppelablage erst in Paperless aufgefallen), darum wird im Treffer-Fall die
sichtbare Variante gewählt.

Der Aufruf erfolgt in der Startsequenz (`lifespan`, `app/main.py:166`), vor dem Start des
Workers und vor der Annahme neuer Arbeit. Alle Artefakte (Code, Tests, Design, Spec) sind
in der Change `recovery-unterbrochener-verarbeitung` enthalten.

181 Tests gruen.

## Zusatz-Feature: Seitenobergrenze mit Freigabe (2026-09-20)

Die zweite der acht benannten Lücken in `baseline-specs-kernpipeline` ist geschlossen:
**Vor dem ersten OCR-Aufruf wird die Seitenzahl gegen `MAX_PAGES_PER_DOCUMENT` geprüft**
(Standard 100, 0 schaltet ab). Darüber wird der Vorgang angehalten statt verarbeitet — es
entstehen keine Kosten.

Zwei Befunde haben das Design gegenüber der ursprünglichen Absicht verschoben:

**Gezählt wird ohne zu rastern.** Die naheliegende Stelle für die Prüfung wäre nach
`extract_pages` gewesen — dort steht die Seitenzahl heute zum ersten Mal fest. Nur rendert
`extract_pages` jede Seite bei 200 DPI, bevor sie feststeht: Ein 800-Seiten-Scan wäre
vollständig in den Arbeitsspeicher gelaufen und dann angehalten worden. Die Grenze hätte
den Schaden von Geld auf Speicher verschoben, statt ihn abzuwenden. Neu ist deshalb
`count_pages` in `app/pages.py` — PDF über dieselbe Bibliothek wie beim Rendern
(`pypdfium2`), damit die gezählte Zahl mit der später extrahierten übereinstimmt; ein Test
belegt die Deckung für PDF und TIFF, ein weiterer, dass beim Zählen nichts gerendert wird.

**Freigabe allein wäre eine Sackgasse gewesen.** Das Original eines angehaltenen Vorgangs
bleibt im Eingangsordner liegen (sonst nähme der Watcher es erneut auf). Ohne zweiten
Ausgang stünde ein Vorgang, den man nicht freigeben will, auf Dauer im Wartezustand.
Ergänzt wurde deshalb **Verwerfen**: Original nach `error`, Vorgang auf `failed`. Kein
sechster Endzustand — `failed` trägt die gewünschte Semantik bereits, der Verlaufseintrag
`discarded` sagt, wie es dazu kam.

Weiteres:

- Neuer Zustand `blocked` als **Wartezustand**: kein `finished_at`, kein Wiederholversuch,
  kein erhöhter Versuchszähler. Die `status`-Spalte ist freier Text ohne CHECK-Constraint,
  ein Schema-Eingriff war dafür nicht nötig; die Freigabe liegt als neue Spalte
  `page_limit_approved` am Vorgang (über den vorhandenen `_MIGRATIONS`-Pfad, mit Test
  gegen eine Bestandsdatenbank ohne die Spalte).
- Beide Entscheidungen laufen als **bedingter** Übergang (`WHERE id = ? AND status =
  'blocked'`). Ohne das hätte ein Doppelklick — oder Freigeben hier und Verwerfen in einer
  zweiten Ansicht — beide Zweige ausgeführt: Das Original wäre in den Fehlerordner
  gewandert, während der Vorgang schon in der Reihe steht. Eine wirkungslose Entscheidung
  antwortet mit `409`, nicht mit einer stillen Weiterleitung.
- Die Wiederaufnahme nach der Freigabe läuft über `claim_due_retries` (bis zu 30 s), nicht
  über einen direkten Zugriff der HTTP-Schicht auf die Worker-Queue. Die Freigabe übersteht
  dadurch einen Neustart zwischen Klick und Verarbeitungsbeginn.
- Die Zustandsmenge war an vier Stellen redundant gepflegt (`DocStatus`, `STATUS_LABELS`,
  `tile_order`, CSS) — ohne Test, der sie zusammenhält. Ein vergessener Eintrag wäre nicht
  aufgefallen, sondern still danebengegangen. Der Test ist jetzt da, gegengeprobt gegen
  alle vier Mutationen. Die Kachelreihe verteilt sich seither über `auto-fit` statt über
  eine fest verdrahtete 5.

**Review-Runde (zwei Reviewer parallel, Kernlogik auf Opus):** Vier Befunde, alle behoben.
Der gewichtigste war ein Wiedergaenger von Ruling R10 aus der Recovery-Change: `discard`
setzte `failed`, **bevor** es die Datei bewegte. Scheitert `move_into` (Rechte auf dem
Fehlerordner, volles Volume), bliebe ein Vorgang auf `failed` zurueck, dessen Original noch
im Eingang liegt — und `find_by_hash_active` schliesst genau `failed` aus, der Watcher legte
die Datei als zweiten Vorgang an. Die Reihenfolge liess sich hier nicht wie in
`_handle_failure` umdrehen (der Anspruch muss gegen eine zeitgleiche Freigabe stehen),
deshalb wird der Uebergang jetzt **zurueckgenommen**. Ausserdem: beide Routen liefen
synchron im Eventloop und haetten beim geraeteuebergreifenden Verschieben eines grossen
Scans den ganzen Dienst angehalten (jetzt `asyncio.to_thread`); eine unbekannte
Dokument-Kennung antwortete mit `409` „nicht mehr angehalten" statt mit `404`; und der
SSE-Fragment-Pfad war nur auf Statuscode geprueft, obwohl ein dort fehlendes `page_limit`
in Jinja still zu einem Leerstring wird. Beim Nachziehen der Tests fielen zwei eigene
Schwaechen auf: eine Tautologie-Assertion (`== 0 or True`) und ein Regex im
Konsistenztest, der ueber einen auskommentierten Selektor hinweg auf die naechste Regel
durchgriff — beide korrigiert und gegengeprobt. Der Test prueft jetzt zusaetzlich, dass
jedes Statusfarb-Token in **beiden** Schema-Bloecken steht.

263 Tests gruen (vorher 181), `ruff` sauber. Alle Artefakte in der Change
`seitenobergrenze-mit-freigabe`; Feature-Doku unter
`feature-documentation/seitenobergrenze.md`.

**Vor einem Rollback** auf eine ältere Fassung: offene angehaltene Vorgänge entscheiden.
Der Zustandswert `blocked` ist dort unbekannt und lässt `DocStatus(...)` beim Zurücklesen
werfen; die zusätzliche Spalte dagegen stört nicht.

## Zusatz-Feature: Bewahrte OCR-Teilergebnisse (2026-09-21)

Die dritte der acht Luecken in `baseline-specs-kernpipeline` ist geschlossen: **Ein
Wiederholversuch bezahlt bereits erkannte Bloecke nicht erneut.**

Bisher sammelte `process()` die Blockergebnisse in einer lokalen Variable; eine Ausnahme im
dritten Block riss die beiden bezahlten mit. Jetzt wird jeder erfolgreiche Block sofort in der
Tabelle `ocr_chunk_cache` abgelegt, und vor jedem Block wird dort nachgesehen. Ruling R14 der
Recovery-Change, das die "erneut bezahlte Texterkennung" als in Kauf genommen benannte, ist
damit erledigt.

**Der Zwischenspeicher wird dem Adapter gereicht, statt das Chunking hochzuziehen.** Die
Blockhoheit liegt laut Spec bei der Engine. Das Chunking in die Pipeline zu ziehen haette den
Zwischenspeicher trivial gemacht, aber dieses Requirement gebrochen und jede kuenftige Engine
gezwungen, ihre Blockgroesse nach aussen zu tragen. Stattdessen nimmt `process()` einen
optionalen Ablageort entgegen, der bereits an Vorgang und Fingerabdruck gebunden ist — der
Adapter kennt nur Blockindizes und erbt die Ersparnis, ohne etwas ueber Pruefsummen zu wissen.

**Gueltig ist ein Block ueber einen Fingerabdruck, nicht ueber die Bilder.** Er hasht
Pruefsumme des Originals, Blockgrenzen, die Schalter der Bildaufbereitung, die
Renderaufloesung sowie Engine, Prozessor und Region. Ein Schluessel ueber die aufbereiteten
Seiten waere exakter, setzte aber bitgenaue Reproduzierbarkeit von Rasterung und Deskew
voraus — im Projekt nirgends belegt. Waere sie auch nur um ein Pixel verletzt, griffe der
Zwischenspeicher nie: Die Funktion liefe mit, ohne je zu wirken. Ohne `file_hash` am Vorgang
wird gar kein Zwischenspeicher verwendet.

Weiteres:

- **Die Drosselung sitzt jetzt hinter dem Nachsehen.** `DOCAI_MAX_PAGES_PER_MINUTE` schuetzt
  die Quota; ohne Anfrage gibt es nichts zu drosseln. Davor stehend waere ein
  Wiederholversuch, der jede Seite aus dem Speicher bedient, genauso langsam wie der
  urspruengliche Lauf — bei 120 Seiten/Minute eine halbe Minute fuer Anfragen, die nie
  stattfinden.
- **Wiederverwendung ist im Verlauf sichtbar.** Sonst saehe ein Lauf, der 60 Seiten in
  Sekunden abschliesst, wie eine Fehlfunktion aus.
- **Freigegeben wird an zwei Stellen, bewusst doppelt:** sofort beim Uebergang in einen
  Endzustand (wobei `transition_from_blocked` `set_status` umgeht und den Aufruf eigens
  braucht) und als Netz im Aufbewahrungsjob, der die Tatsache selbst prueft statt auf
  Disziplin an jeder kuenftigen Aufrufstelle zu bauen. `CHUNK_CACHE_RETENTION_DAYS` (7)
  schaltet bei 0 nur das Verfallen ab, nicht das Raeumen abgeschlossener Vorgaenge.
- **Fehler des Zwischenspeichers brechen nichts ab** (`SafeChunkStore`): Ein nicht bewahrter
  Block kostet einen erneuten Aufruf, ein abgebrochener Lauf kostet alle. Eine unlesbare
  Zeile gilt als nicht vorhanden.
- **Korrektur einer Annahme aus der Planung:** Task 3.2 ging davon aus, der `FakeAdapter` in
  den Tests laufe unveraendert weiter. `process` ist aber eine abstrakte Methode — ein
  Testdouble muss dem erweiterten Vertrag folgen (eine Zeile). Rueckwaerts kompatibel blieb
  dagegen der Fortschritts-Callback, als Protokoll mit Vorgabewert.

**Abschlussreview (Opus, ueber den ganzen Feature-Diff) — vier Important, alle behoben:**

- **Eine leere Engine-Antwort waere dauerhaft festgeschrieben worden.** Ein Document mit
  null Seiten wurde abgelegt; `[]` ist nicht `None` und galt beim naechsten Lauf als
  Treffer — der Retry haette den fehlenden Textlayer nie mehr geheilt. Die Spalte
  `page_count` wurde geschrieben und nie gelesen. Jetzt pruefen zwei Ebenen unabhaengig:
  das Repository verwirft `page_count <= 0`, der Adapter vergleicht gegen die tatsaechliche
  Blocklaenge (faengt auch "zu wenige, aber mehr als null").
- **Die Pruefsumme alterte gegenueber der Datei auf der Platte.** `doc.file_hash` stammte
  aus der Aufnahme, gerendert wurde aus der Datei im Eingangsordner — die waehrend des
  15-Minuten-Retry-Fensters dort liegen bleibt. Wird sie in diesem Fenster durch eine andere
  Datei gleichen Namens ersetzt, waeren bewahrte Bloecke des alten Dokuments ueber die
  Bilder des neuen gelegt worden: ein *falscher* Textlayer, der schwerste denkbare Schaden
  dieser Funktion. Der Hash wird jetzt je Lauf frisch aus der gelesenen Datei gebildet; bei
  Abweichung greifen die alten Eintraege von selbst nicht mehr, und eine Protokollzeile
  nennt es.
- **Der "engine-unabhaengige" Zwischenspeicher hatte einen engine-abhaengigen
  Fingerabdruck** (`docai_*`-Felder fest in `pipeline.py`). Jetzt deklariert jede Engine
  ueber `OcrAdapter.identity`, was sie identifiziert; Document AI baut sie aus Projekt,
  Region und Prozessor — das schliesst zugleich die zuvor fehlende `GCP_PROJECT_ID`.
- **Der Test fuer den gemischten Lauf konnte nicht fehlschlagen.** Er mass die Wanduhr
  gegen 1,5 s; nachgemessen lag die Regression bei 1,004 s und waere gruen geblieben. Er
  belegt jetzt direkt, welche Seiten gedrosselt wurden.

Dazu sieben Minor (u. a. ein tautologischer Test, die Fehlerhuelle eine Ebene zu tief, ein
fehlender Integrationstest ueber die Naht zwischen echtem Adapter und echtem Store). Die
Huelle sitzt jetzt in der Pipeline statt im Adapter — damit gilt die Spec-Garantie "das
Bewahren darf den Lauf nicht zum Scheitern bringen" fuer jede kuenftige Engine automatisch
statt nur durch deren Disziplin.

Geparkt mit Begruendung: Der Adapter-Vertrag schreibt die Laengenpruefung nicht als Pflicht
fest (nur ein Adapter existiert — gehoert in die Change, die eine zweite Engine einfuehrt),
und ein Test-Double huellt seinen Store doppelt (harmlos, die Naht ist anderweitig
abgedeckt).

320 Tests gruen (vorher 263), `ruff` sauber. Feature-Doku unter
`feature-documentation/chunk-teilergebnisse.md`; `ocr-adapter.md` beschreibt den erweiterten
Vertrag fuer kuenftige Engines.

## Zusatz-Feature: Startvalidierung und Health-Check (2026-09-21)

Die vierte und fünfte der acht Lücken in `baseline-specs-kernpipeline` sind geschlossen:
**Eine fehlende oder falsche Pflichtangabe wird beim Start abgewiesen, nicht erst beim
ersten Dokument als Google-API-Fehler sichtbar**, und **`/healthz` meldet die tatsächliche
Betriebsbereitschaft**, nicht mehr unbedingt `ok`. Dazu ein `HEALTHCHECK` in `Dockerfile`
und `docker-compose.example.yml`.

Drei Befunde haben das Design gegenüber der ursprünglichen Absicht verschoben:

**Eine Design-Annahme war sachlich falsch.** Die erste Fassung wollte `CHUNK_SIZE_PAGES`
auf einen Wertebereich prüfen — mit der Begründung, `0` hieße „kein Block wird
verarbeitet" und ein Wert über dem Limit werde von der Engine abgelehnt. Beides widerlegt:
`DocumentAiAdapter.page_limit` klemmt jeden Wert ≤ 0 ohnehin auf das Engine-Limit. Die
Prüfung ist auf `RETRY_DELAY_MINUTES` eingeengt worden, den einzigen Zähler, bei dem ein
Tippfehler Geld kostet — bei ≤ 0 entfällt die Pause zwischen Wiederholversuchen
vollständig, und ein dauerhaft scheiterndes Dokument verbraucht alle Versuche in Sekunden,
jeden mit einem vollen, bezahlten OCR-Aufruf.

**Ein case-sensitiver Vergleich hätte funktionierende Installationen lahmgelegt.**
`get_adapter()` normalisiert `OCR_PROVIDER` seit immer mit `.lower()`, die neue Prüfung
zunächst nicht. Ein Anwender mit `OCR_PROVIDER=DocumentAI` hätte nach dieser Change einen
Dienst gehabt, der nicht mehr startet — dazu hätte der übersprungene Zweig die echten
Lücken verschluckt. Im Review gefunden und behoben.

**Die Gesundheitsbewertung stand nur in Prosa.** Dass eine abgeschaltete
Paperless-Schleife (`not_started`) und eine unter Last kurzzeitig nicht erreichbare
Datenbank (`busy`) als gesund gelten, war Kommentar, nicht Typ. Die naheliegende
Implementierung (`alle == running and db == usable`) hätte jede Standardinstallation
(Standardkonfiguration läuft mit `FEATURE_PAPERLESS_SYNC=false`) dauerhaft mit `503`
antworten lassen — der Fehler wäre erst am NAS aufgefallen. Als `healthy`-Eigenschaft an
`TaskState` bzw. `DatabaseHealthState` ist er jetzt nicht mehr machbar.

**Die offene Design-Annahme wurde am echten Container geprüft:** Ob uvicorn bei einer
Ausnahme in `lifespan` den Prozess wirklich beendet, statt lauschend hängen zu bleiben.
Ein Abbild wurde ohne Restart-Policy mit absichtlich unvollständiger ENV gestartet: Der
Prozess endete tatsächlich, mit Exit-Code `3`, `State.Running=false` — kein lauschendes
Hängenbleiben. Ein härterer Abbruch war damit nicht nötig.

Weiteres:

- Die Ablehnung erscheint zweimal: als zusammenhängender Block über `log.error`, dann als
  Ausnahme — sonst stünde die Begründung nur im Traceback zwischen Starlette- und
  uvicorn-Rahmen.
- Die Schreibprobe der vier Arbeitsordner und des Datenbank-Verzeichnisses schreibt
  tatsächlich (`tempfile.NamedTemporaryFile`), statt `os.access` zu befragen — der Prozess
  läuft als root, und `os.access` antwortet für root fast immer mit „ja", auch auf einem
  schreibgeschützt eingehängten Volume. Sie fängt den in der Praxis relevanten Fall (falsch
  eingehängter Ordner), nicht falsche Berechtigungen als root.
- Der Container erreicht `healthy` bereits nach rund 20 Sekunden, nicht erst nach Ablauf
  der 120-Sekunden-Anlaufzeit — korrektes Docker-Verhalten (`start_period` schont nur die
  Zählung der Fehlversuche, verzögert aber keinen Erfolg), belegt am echten Container.

Für den Rollout festgehalten: **Vor dem `pull` ist die laufende `.env` vollständig gegen
die Tabelle in
[`feature-documentation/konfiguration.md`](../feature-documentation/konfiguration.md#startvalidierung-was-beim-start-pflicht-ist)
abzugleichen** — nicht nur die Feature-Schalter. Ein gesetzter Schalter ohne die
zugehörigen Angaben war bisher lautlos wirkungslos und ist nach dieser Change ein
**Startfehler**, ebenso ein als `:ro` eingehängter Arbeitsordner (bisher folgenlos, weil
nur beim endgültigen Scheitern beschrieben) oder ein zu kurzes `RETRY_DELAY_MINUTES` bei
aktivem Retry.

**Ein Rollback ist folgenlos:** keine neue Spalte, kein neuer Zustandswert, keine
Datenmigration.

373 Tests grün (vorher 320), `ruff` sauber. Feature-Doku unter
`feature-documentation/startvalidierung-und-healthcheck.md`; ergänzt in
`konfiguration.md` (Pflichttabelle) und `docker-deployment.md` (`HEALTHCHECK`).

## Bewusste Abweichungen vom PRD-Tech-Stack

- UI ohne HTMX/Tailwind-Laufzeit: serverseitiges Jinja2 + offline-CSS + Vanilla-JS-SSE
  (LAN-only, keine Cloud-/Node-Abhängigkeit). Funktional identisch (Live-Updates via SSE).
- `pypdfium2` ergänzt für PDF→Bild-Rasterung (keine System-Abhängigkeit).
- **Kein lokales Auto-Rotate** (PRD §3.1 nennt es als Vorverarbeitungsschritt): Die Heuristik
  über die Varianz der Zeilensummen kann 0° nicht von 180° (bzw. 90° nicht von 270°)
  unterscheiden — die Werte sind mathematisch identisch, die Entscheidung fiel nur über den
  Fließkomma-Rundungsfehler und drehte ~22 % korrekt ausgerichteter Seiten zufällig (oft auf
  den Kopf). Schritt entfernt; Orientierung übernimmt Document AI. `PREPROCESS_AUTOROTATE`
  entfällt. Siehe `feature-documentation/bildvorverarbeitung.md`.

## Behoben aus dem Produktivbetrieb: Korrespondenten je Lauf statt je Dokument (2026-09-23)

Nach dem Rollout der Startvalidierung fiel im NAS-Log ein Muster auf, das nichts mit jener
Change zu tun hatte: rund 130 Anfragen an `/api/correspondents/<id>/` in 15 Sekunden, viele
davon **derselbe** Korrespondent — 173, 28, 87 und 191 je fünf- bis achtmal.

Ursache war ein Abruf je Dokument ohne jede Wiederverwendung. `_sync_invoices` läuft über
**alle** Dokumente des Rechnungs-Dokumententyps und löste für jedes den Korrespondenten
einzeln auf — bei **jedem** Sync-Lauf erneut, also dauerhaft alle
`PAPERLESS_SYNC_INTERVAL_SECONDS`. Dasselbe in `_sync_sevdesk_tag` und im
KI-Empfänger-Batch.

Bemerkenswert daran: Unmittelbar unter dem Aufruf schützt sich der Code sorgfältig gegen
unnötige **Events** („damit ein SYNCED-Event nur bei echter Änderung entsteht — sonst würde
`invoice_events` bei jedem Idle-Sync unbegrenzt wachsen"). Genau dieselbe Überlegung fehlte
beim HTTP-Aufruf: Der lag **vor** dieser Prüfung und geschah immer. Die Sammelabfrage, die
das löst (`PaperlessClient.correspondent_map()`), lag die ganze Zeit in derselben Datei —
sie wurde nur an diesen Stellen nicht benutzt.

**Die Karte wird je Lauf gebaut, nicht je Prozess.** Es gibt bereits ein prozessweites
`_corr_map_cached` für die Empfänger-Übersicht; das mitzubenutzen wäre die naheliegende
Abkürzung und der falsche Tausch gewesen — ein in Paperless umbenannter Korrespondent
stünde dann bis zum Neustart falsch in den Rechnungen. Eine Karte je Lauf drückt die Last
genauso, ohne Frische aufzugeben. Sync-Lauf und KI-Batch bauen getrennte Karten.

Zwei Ränder sind bewusst behandelt: Der Einzelvorschlag für **ein** Dokument holt weiterhin
nur diesen einen Namen (die volle Karte zu laden wäre dort teurer als vorher), und eine ID,
die nicht in der Karte steht — ein nach dem Kartenbau angelegter Korrespondent — wird über
die Einzelabfrage nachgeschlagen, statt still als „kein Korrespondent" in der Rechnung zu
landen.

**Was der Fix nicht beseitigt:** `correspondent_map()` ist paginiert. Die
*dokumentenabhängige* Last — ein Abruf je Rechnung, der eigentliche Befund — ist weg; eine
*korrespondentenabhängige* Restzahl (eine Anfrage je API-Seite) bleibt und war nie das
Problem.

Der entscheidende Test zählt **Anfragen**, nicht Ergebnisse, und wird rot, sobald jemand die
Einzelabrufe zurückbringt. 387 → 393 Tests.

Nicht in die Lückentabelle von `baseline-specs-kernpipeline` aufgenommen: Die führt die
fünf Kern-Capabilities und hat eine Spalte „Betroffene Capability" — die Paperless-Integration
ist dort ausdrücklich nicht aufgenommen (Phase 2), eine Zeile ohne Capability wäre ein
Fremdkörper.

## Zusatz-Feature: Datei-Upload über das Web-UI (2026-09-27)

Bisher gelangten Dokumente ausschließlich über einen überwachten Eingangsordner (NAS-Freigabe) in den Dienst. Das Web-UI erlaubt jetzt auch direktes Hochladen ohne Datei-Manager-Zugriff.

**Design:**

Der Upload **endet an der Ablage im Eingangsordner**; ab dort läuft die bestehende Verarbeitungs-Pipeline unverändert. Das Web-UI tritt nicht in die Verarbeitung ein — es schiebt die Datei nur in die Warteschlange, wie eine NAS-Kopie das täte.

Zwei kritische Details:

1. **Stabilitätsfenster-Schutz:** Würde die Datei direkt unter ihrem Zielnamen geschrieben, könnte eine unterbrochene Übertragung vom Stabilitätsfenster als vollständig gewertet werden — das Fenster misst nur die Größenkonstanz der existierenden Datei, nicht die Existenz selbst. Ein halbes PDF könnte in die Verarbeitung gehen. Lösung: Schreiben unter einem Zwischenpfad mit Suffix (z. B. `scan.pdf.part`), erst nach erfolgreichem Abschluss atomares Umbenennen auf den Zielnamen via `os.replace()`. So existiert der Zielname nie unvollständig.

2. **Gleichzeitige Uploads:** Zwei Uploads mit demselben Namen müssen eine Kollision vermeiden. Der Zielname wird provisorisch vor dem Schreiben bestimmt (Basis für den Zwischenpfad), dann unmittelbar vor `os.replace()` unter einem Lock (`_replace_lock`) erneut ermittelt. Ohne diesen zweiten, gesperrten Blick könnten beide dieselbe Zieldatei sehen und der zweite würde das Ergebnis des ersten lautlos überschreiben. Das Schreiben selbst bleibt parallel; serialisiert wird nur die kurze Namensentscheidung.

**Rückmeldung:** Die Antwort ist ein Redirect zum Dashboard mit Query-Parametern (`upload_ok=N`, `upload_format=name1&...`, `upload_fehler=name1&...`). Das Dashboard wertet sie aus und zeigt Erfolgs-, Info- und Fehlermeldungen — transient, einmalig beim Laden. Kein Flash-Speicher nötig, da keine Session-Middleware vorhanden ist (LAN-only, keine Authentifizierung).

**Verzögerte Sichtbarkeit:** Eine hochgeladene Datei erscheint nicht sofort in der Übersicht — bis zu 2 s Poll-Intervall + 6 s Stabilitätsfenster, also bis zu 8 s. Absicht: Ein Upload vom lokalen PC ist schneller als vom Netzwerk; die Verzögerung verhindert Verwirrung über stockende Übertragungen.

**Bewusst ausgelassen:** Authentifizierung, Größenbegrenzung, Kamera-Aufnahme, Zusammenfassen mehrerer Bilder.

Endpunkt: `POST /upload` in `app/main.py`. Funktionen: `sanitize_upload_filename()`, `store_upload()` in `app/fileops.py`. UI: Formular + Rückmeldungen in `app/templates/dashboard.html`.

421 Tests grün (Ausgangspunkt 393, davon 25 aus dem ursprünglichen Feature plus 3 aus
der anschließenden Fix-Welle der Schlussreview), `ruff` sauber. Feature-Doku:
`feature-documentation/datei-upload.md`.

PRD §3.3 aktualisiert: „Kein manueller Datei-Upload" entfernt, Einschränkung ersetzt durch „Der Upload endet im Eingangsordner."

### Offene Befunde aus der Schlussreview

Die Schlussreview des Branches hat vier Punkte gefunden, die bewusst **nicht** in diesem Change
behoben wurden. Vollständige Begründung je Punkt in
`openspec/changes/archive/2026-09-28-datei-upload-web-ui/review-log.md`.

1. **`app/watcher.py`, `_emitted` — Defekt im unveränderten Code.** Eine Datei kann dauerhaft im
   Eingangsordner liegen bleiben, wenn sie einen gerade freigewordenen Namen wiederbelegt, bevor
   ein Poll die Abwesenheit registriert: `self._emitted &= present` entfernt einen Pfad nur, wenn
   ein Poll ihn abwesend sieht, und `poll` überspringt anschließend jeden Pfad in `_emitted`. Die
   Datei bleibt ohne Vorgang und ohne Fehlermeldung liegen. Besteht unabhängig vom Upload und
   betrifft auch SMB-Kopien; der Upload macht die Wiederbelegung desselben Namens nur
   wahrscheinlicher. **Verdient einen eigenen Change.**
2. **Nebenläufigkeitstest zum Zwischenpfad** (`tests/test_fileops.py`) ist an das
   Implementierungsdetail `mode == "xb"` gekoppelt und fängt eine Rückdrehung auf
   prüfen-und-öffnen nur in rund 90 % der Läufe (empirisch über 30 Läufe gemessen).
3. **Sehr lange Dateinamen** scheitern im Upload mit `ENAMETOOLONG`, weil der Zwischenpfad um die
   Länge des Teil-Suffix länger ist als der Zielname — mit Umlauten ab etwa 126 Zeichen. Dieselbe
   Datei läuft per SMB-Kopie anstandslos durch.
4. **Die Rückmeldung wächst unbegrenzt** mit der Zahl abgewiesener Dateien. Jenseits der
   16-KiB-Grenze des `Location`-Headers sieht der Nutzer statt der Fehlerliste eine abgewiesene
   Anfrage und erfährt gar nichts.

## Nice-to-have (später)

- Weitere OCR-Adapter (Cloud Vision, AWS Textract) — Interface vorbereitet.
- Confidence-Score-Auswertung mit Qualitätswarnung im UI.

## Korrektur des SevDesk-Payloads (2026-09-28)

**Befund:** Der Export nach SevDesk hat nie funktioniert — 0 von 200 Rechnungen mit Status
`done`, die erste exportierte Rechnung scheiterte an
`422 Unprocessable Entity` auf `/Voucher/Factory/saveVoucher`.

**Ursache:** Der Beleg-Payload war unvollständig. Ein Abgleich mit 25 real existierenden
Belegen des Mandanten (lesend über `GET /Voucher`) zeigte, dass `voucherDate`,
`deliveryDate`, `currency` und `taxRule` dort ausnahmslos gesetzt sind und ein Lieferant
(`supplier` oder `supplierName`) nie fehlt — in Lectors Payload fehlten alle vier. Zusätzlich
wurde ein Feld `type` gesendet, das es im Voucher-Modell nicht gibt.

Der Fehler konnte so lange unbemerkt bleiben, weil es **keinen einzigen Test** für
`SevdeskClient` gab: `tests/test_invoices_repo.py` prüft ausschließlich die
Fehlerklassifizierung gegen Fakes, nie den tatsächlichen Payload.

**Behoben:**

- Pflichtfelder ergänzt, `type` entfernt (`app/sevdesk.py`); `taxRule` fest auf ID 10
  („Nicht vorsteuerabziehbare Aufwendungen", entspricht den Bestandsbelegen).
- Belegdatum, Lieferant und Währung kommen aus der Rechnung
  (`app/paperless_sync.py:export_invoice`).
- `_raise_for_status()` ersetzt `raise_for_status()` und hängt die SevDesk-Begründung aus
  dem Antwortkörper an die Fehlermeldung — bisher ging sie verloren, sodass in der UI nur
  „Client error '422 …'" stand. Der Ausnahmetyp bleibt `httpx.HTTPStatusError`, damit die
  Retry-Klassifizierung (4xx retrybar / 5xx mehrdeutig) unverändert greift.
- `tests/test_sevdesk.py` neu: hält Pflichtfelder und Fehlerweitergabe fest (4 Tests).

**Offen:** Die Beleganlage ist noch **nicht** gegen die echte API verifiziert — der Fix
beruht auf dem Abgleich mit den Bestandsbelegen, nicht auf einem erfolgreichen Testlauf.
Schlägt der Export erneut fehl, nennt die UI-Fehlermeldung nun den genauen Grund.

## UI-Designsystem und Texte (2026-09-29)

- [x] `PRODUCT.md` und `DESIGN.md` (Leitbild „Das Stellwerk“) samt `.impeccable/design.json`
      angelegt — Referenz für künftige UI-Arbeit.
- [x] Politur: kein Überlaufen langer Dateinamen (Desktop/Mobil), einheitliche Titelstufen,
      Einrichtungshinweise als `.notice--info` statt Rot, Hover-Token `--accent-strong`
      (siehe `feature-documentation/ui-erscheinungsbild.md`).
- [x] Texte: Rohwerte (Dokumenttyp, Ereignistyp, Zahldaten-Herkunft) mit Anzeigenamen,
      Beträge deutsch („1.240,50 EUR”), Status „Fehlgeschlagen” statt „Fehler”, Leerzustände
      mit/ohne Filter, Fehlerzustände mit Wiederherstellungsweg, Retry-Meldung in Ortszeit,
      `aria-label` an Formularfeldern (siehe `feature-documentation/ui-texte.md`).

## Zusatz-Feature: Anmeldung über Paperless (web-zugang) — in Umsetzung

Bisher war die Weboberfläche bewusst ohne Anmeldung gebaut (LAN-only). Künftig kann der
Dienst hinter einem öffentlich erreichbaren HTTPS-Proxy betrieben werden, mit Anmeldung über
die angebundene Paperless-Instanz. Ein Modus-Schalter `AUTH_MODE` lässt beide Betriebsweisen zu.

| Task | Status |
|---|---|
| 1. Konfiguration & Abhängigkeiten (`itsdangerous`, Sitzungsgeheimnis-Laden) | ✅ |
| 2. Prüfung gegen Paperless (`obtain_token()`, `LoginResult`-Enum) | ✅ (MFA im Betrieb bestätigt) |
| 3. Zugangsschicht (Drosselung, Herkunftsprüfung, Middleware, Routen `/login`, `/logout`, `/auth/status`) | ✅ |
| 4. Härtung (Security-Header, entfernte `/docs`) | ✅ |
| 5. Oberfläche (Login-Template, Abmelde-Button, `app.js` → `/auth/status`) | ✅ |
| 6. Betrieb & Dokumentation | ✅ (produktiv unter `https://lector.nerd-wg.eu`) |
| 7. Nachträge aus dem Security-Review (7.1–7.3) | ✅ |

**Stand (2026-10-12):** Umgesetzt, produktiv im Einsatz und als OpenSpec-Change archiviert
(`openspec/changes/archive/2026-10-12-paperless-anmeldung/`, neue Haupt-Spec `web-zugang`).
Nach dem Go-live behoben: Umleitungsschleife auf der Anmeldeseite (`app.js` lief dort mit;
`next` verschachtelte sich bis HTTP 431). Fix: Anmeldeseite ohne `app.js`, keine Umleitung auf
`/login`, `/login` und `/logout` als Rücksprungziel ausgeschlossen.

### Security-Review-Nachträge (7.1)

Befunde aus der Sicherheitsprüfung behoben:

1. **Drosselung gegen parallele Anfragen:** `try_begin()` reserviert einen Versuch **vor** dem
   Paperless-Aufruf und blockiert gleichzeitige Versuche desselben Nutzers. Nur `finish()` gibt
   ihn frei. Mit dieser Reservierung zählen auch laufende (noch nicht antwortete) Versuche wie
   Fehlversuche, die Sperre lässt sich nicht per Parallelität umgehen.

2. **MFA_REQUIRED als Fehlversuch:** Ein fehlender MFA-Code ist kein kostenloses Orakel mehr —
   wird gezählt und trägt zur Sperre bei. Falscher Code zählt weiterhin als `INVALID`.

3. **Engere MFA-Erkennung:** Nicht jede `400`-Antwort ist MFA-Fehler — nur wenn `code`
   als DRF-Feldname oder Keywords (`mfa`, `totp`, etc.) im Body stehen.

4. **IPv6-/64-Normalisierung und Verdrängung:** IPv6-Adressen werden auf das `/64`-Präfix
   normalisiert (typisches Angreifer-Subnetz); bei Speicherdruck werden älteste, nicht-gesperrte
   Schlüssel zuerst entfernt. Damit bleibt die Drosselung stabil auch bei rotierendem IPv6.

5. **Keine Redirects in `obtain_token()`:** `httpx.AsyncClient` läuft mit `follow_redirects=False`.
   Eine Redirect-Antwort gilt als `UNAVAILABLE` und wird nicht verfolgt (Passwort-Sicherheit).

6. **Content-Type-Filter auf Rechnungsvorschau:** `GET /invoices/{id}/preview` reicht die
   Paperless-Antwort nur durch, wenn sie `application/pdf` oder ein Rasterbild
   (`image/png|jpeg|gif|webp|tiff`) ist, sonst HTTP 415. So kann kein HTML/SVG aus Paperless
   auf Lectors Origin ausgeführt werden.

7. **Eigene CSP der Rechnungsvorschau:** `default-src 'self'; script-src 'none';
   frame-ancestors 'self'` — einbettbar nur in Lectors eigene Seiten, ohne Skriptausführung.

8. **Startwarnung auch bei leerem/`*` FORWARDED_ALLOW_IPS:** `warn_auth_proxy_config()` warnt nicht
   nur bei fehlendem, sondern auch bei leerem oder Wildcard-Wert.

### Serverseitige Sitzungsliste (7.2)

Ein rein zustandsloses Cookie bleibt nach dem Abmelden als Kopie gültig (und würde sich gleitend
verlängern). Deshalb: Neue Tabelle `web_sessions` mit Spalten `id` (Sitzungs-ID), `username`,
`created_at` (90-Tage-Grenze), `last_seen_at` (30-Tage-Grenze).

- **Gültigkeitsprüfung drei Ebenen:** Signatur OK (Cookie) + Zeile existiert (DB) + Fristen OK
  (Laufzeiten).
- **Neue `sid` bei jeder Anmeldung:** Session Fixation ausgeschlossen.
- **Abmelden nutzerspezifisch:** Nur die eigene `sid`-Zeile wird gelöscht; andere Geräte bleiben
  angemeldet.
- **Kopierte Cookies ungültig nach Abmelden:** Da die `sid` fehlt, funktioniert die Kopie nicht.
- **Aufräumen stündlich + beim Start:** Retention-Job und Lifespan-Aufruf.
- **`last_seen_at` gedrosselt:** Höchstens einmal pro Minute geschrieben (SSE/Polling-Overhead).

**Bewusste Abweichungen vom Design:**

1. **Eigene Sitzungs-Middleware statt Starlette-`SessionMiddleware`:** Deren Secret muss beim
   Einhängen feststehen; hier kommt es erst aus dem Lifespan (Settings + `session.key`-Datei).
   Format, Verhalten und Cookie-Attribute sind identisch (`TimestampSigner`, base64-JSON,
   gleitende 30-Tage-Laufzeit). Die Middleware ist immer eingehängt, reicht im Modus `none`
   unverändert durch.

2. **Auth-Routen liefern `404` im Modus `none`:** `/login`, `/logout`, `/auth/status` sind
   im Modus `none` nicht vorhanden — nicht nur ungenutzt, sondern nicht erreichbar. Das
   vereinfacht die Tests und vermeidet Verwirrung über „Login-Seite sichtbar obwohl anmeldefrei”.

3. **Leere Angaben zählen nicht als Fehlversuch:** Fehlt Nutzername oder Passwort, meldet die
   Seite „Anmeldung fehlgeschlagen“, ohne Paperless zu fragen und ohne die Drosselung zu
   belasten.

4. **Anfragen ohne `text/html` im Accept erhalten `401` statt `303`:** Scripts und Tools
   (z. B. `curl`) erhalten einen HTTP-Statuscode, keine Umleitung — dasselbe Verhalten wie
   Fragmente und SSE. Damit ist ein automatisierter Zugriff sofort erkennbar.

**Offen / ausstehend:** nichts. Task 2.2 (MFA) wurde am 2026-10-12 im Betrieb bestätigt:
Die Anmeldung mit MFA-Code funktioniert. Der echte Antworttext von Paperless liegt nicht als
Testfixture vor; die Tests nutzen nachgebildete Antworten.

**Dokumentation:** `feature-documentation/web-zugang.md` (aktualisiert mit serverseitigen Sitzungen,
Drosselung, obtain_token, FORWARDED_ALLOW_IPS-Hinweis), `feature-documentation/datenhaltung.md`
(web_sessions-Tabelle); aktualisiert in `.env.example`, `docker-compose.example.yml`, `konfiguration.md`,
`web-ui-sse.md`, `datei-upload.md`, `README.md`, `PRODUCT.md` und `CLAUDE.md`.

## Zusatz-Feature: iOS-App mit App-Schnittstelle (ios-app) — im Einsatz

Belege lassen sich direkt vom iPhone übergeben (Scanner, Fotos, Teilen-Menü), und die App
zeigt die Historie wie das Dashboard, einschließlich Freigeben und Verwerfen angehaltener
Vorgänge. Server-seitig kommt dafür eine JSON-Schnittstelle unter `/api/` hinzu. Die
Anmeldung läuft wie in der Weboberfläche über Paperless; die App weist ihre Sitzung mit einem
Zugangsschlüssel statt mit einem Cookie nach. OpenSpec-Change archiviert unter `openspec/changes/archive/2026-10-13-ios-app/` (neue Haupt-Specs `app-schnittstelle` und `ios-app`).

| Task | Status |
|---|---|
| 1. Zugangsschlüssel in der Zugangsschicht (Bearer-Weiche, gemeinsamer Anmeldekern) | ✅ |
| 2. App-Schnittstelle (`app/api.py`: Info, Login/Logout, Liste, Detail, Entscheidungen, Upload) | ✅ |
| 3. iOS-Projektgerüst (`ios/`, XcodeGen, App + Share Extension) | ✅ |
| 4. iOS: Netzwerk, Einrichtung der Serveradresse, Anmeldung, Abmelden/Server wechseln | ✅ |
| 5. iOS: Historie, Live-Aktualisierung, Detail mit Entscheidungen | ✅ |
| 6. iOS: PDF-Erzeugung, Scanner/Fotos, Teilen-Menü (Geräteprüfung teilweise, Rest zurückgestellt) | ✅ |
| 7. Abnahme auf dem Gerät (teilweise, Rest zurückgestellt), Dokumentation, Fortschritt/Graph | ✅ |

**Stand (2026-10-13):** Server-Image `git-1979ddd` läuft auf dem NAS, Build 0.1.0 (1) ist per
TestFlight auf dem iPhone. Bestätigt sind Einrichtung, Anmeldung und das Teilen-Menü (zwei
PDFs aus Mail, beide bis „Fertig“ verarbeitet). Die übrige Geräteabnahme (Scanner, Fotos,
Live-Strom durch den Proxy, E-Rechnung, Freigabe, Randfälle des Teilen-Menüs) ist auf Wunsch
zurückgestellt; Fehler aus dem Alltag werden nachgemeldet. Checkliste:
`feature-documentation/ios-app/abnahme.md`. Build 0.1.0 (2) mit dem Scan-Fix ist seit 2026-10-16 bei
TestFlight. Build 0.1.0 (3) mit der Anmeldung über die KIT-Plattform am 2026-12-20 hochgeladen; für den nächsten Upload `CURRENT_PROJECT_VERSION` in `ios/project.yml` auf 4 erhöhen. Vor einer Veröffentlichung über
TestFlight hinaus fehlen noch ein echtes App-Symbol und die Prüfung des Privacy-Manifests.

**Bewusste Entscheidungen bei der Umsetzung:**

1. **Ereignisstrom unverändert:** `/events` sendet weiterhin `data: doc:<id>` (daneben
   `inv:`, `rec:`, `batch:`). Die App wertet nur `doc:` aus; die Weboberfläche bleibt
   unberührt.
2. **Pfade werden maskiert:** Fehlermeldungen und Verlaufseinträge enthalten in der
   Schnittstelle nur Dateinamen, keine NAS-Pfade. Die Weboberfläche zeigt die gespeicherten
   Texte weiter vollständig.
3. **TIFF aus dem Teilen-Menü bleibt unverändert**, nur Bilder aus Kamera, Mediathek und
   geteilte Fotoformate werden zu PDF.
4. **Keine Schemaänderung:** App-Sitzungen sind Zeilen in `web_sessions`; der Schlüssel ist
   die mit eigenem Salt signierte Sitzungskennung.

**Dokumentation:** `feature-documentation/app-schnittstelle.md`, `feature-documentation/ios-app/`,
`ios/README.md`; aktualisiert `web-zugang.md`, `datei-upload.md`, `feature-documentation/README.md`.

### Behoben: Kamera-Scan ohne Übergabe (ios-app, 2026-10-16)

**Befund:** Ein mit der Kamera gescannter Beleg zeigte in der iOS-App „Senden fehlgeschlagen.“.
Im Server-Log erschien kein `POST /api/v1/upload`. Die Fotoauswahl über denselben Upload-Weg
funktionierte.

**Ursache:** Das Übergabeblatt öffnete sich, während die Scanner-Ansicht schloss. Das Blatt wurde
dabei einmal abgeräumt, `onDisappear` löschte den Arbeitsordner mit dem fertigen PDF. Beim
Hochladen fehlte die Datei (`UploadFehler.dateiNichtLesbar`), gemeldet wurde nur die Sammelmeldung.

**Fix** (Change `openspec/changes/fix-scan-uebergabe/`):

- Der Scanner merkt sich die Bilder (`ausstehenderScan`) und schließt nur. Die Übergabe startet im
  `onDismiss` der Vollbild-Ansicht, also erst nach dem Schließen des Scanners.
- Aufgeräumt wird im `onDismiss` des Übergabeblatts (`HauptAnsicht.nachErfassung`), nicht mehr in
  `onDisappear` der Ansicht.
- `starten()` prüft nach der PDF-Erzeugung auf Abbruch und lädt dann nicht hoch.
- Fehlt die vorbereitete Datei beim Senden, lautet die Meldung „Der vorbereitete Beleg liegt nicht
  mehr vor. Bitte neu erfassen.“ (Zustand `abgewiesen`, ohne „Erneut senden“).
- Regressionstest: UI-Test `testScanWegUebergibt` über das Startargument `-UITEST_TESTSCAN` (nur
  Debug). Vor dem Fix lief er rot: Statt `erfassung.uebergeben` erschien `erfassung.fehler`, der
  Fehler ist damit im Simulator reproduziert.
- Nacharbeit aus dem Review (D6): `HauptAnsicht.uebergeben` räumt ein vorgemerktes `offeneErfassung`
  vor dem Überschreiben auf, und `ErfassungsModell.verwaisteAufraeumen(ausser:)` löscht beim Erscheinen
  von `HauptAnsicht` liegengebliebene `erfassung-*`-Ordner (Reste nach Absturz oder abgelaufener Sitzung).
- Nacharbeit aus dem Review (D7): `UploadFehler.rumpfNichtSchreibbar` (neu) trennt einen nicht
  schreibbaren Upload-Rumpf von der fehlenden Quelldatei (`dateiNichtLesbar`). Meldung dazu: „Der Beleg
  konnte nicht zum Senden vorbereitet werden. Ist der Gerätespeicher voll?“, Zustand `fehlgeschlagen`
  mit „Erneut senden“.

**Teststand (2026-10-16, Simulator iPhone 17 Pro):** 151 Unit-Tests in 20 Suites und 22 UI-Tests
grün, Release-Build mit `SWIFT_TREAT_WARNINGS_AS_ERRORS=YES` sauber.

**Stand:** Build 0.1.0 (2) am 2026-10-16 zu TestFlight hochgeladen (Merge `1018e20`). Auf dem iPhone bestätigt: dreiseitiger Scan wird übergeben, Fehlschlag im Flugmodus und
„Erneut senden“ funktionieren (`feature-documentation/ios-app/abnahme.md`, Abschnitte 3 und 5).

## Zusatz-Feature: Agenten-Zugang auf Paperless über MCP (paperless-mcp-anbindung) — im Einsatz

KI-Agents (claude.ai, Claude Code, n8n) greifen über den Community-MCP-Server
`OrellBuehler/paperless-mcp` (v1.4.1, gepinnt) auf Paperless zu. Kein Lector-Code: Begleitdienst
im Paperless-Compose. Rechte- und Sichtbarkeitsgrenzen liegen in Paperless (Gruppe `agents`,
ein Benutzer je Client, Stufe 2: lesen und Metadaten pflegen, kein Löschen/Hochladen/keine
Rechteverwaltung). Der Dienst-Token ist ein Zufallswert ohne Paperless-Benutzer (im Quellcode
geprüft: nur für die ausgeschaltete semantische Suche). Doku: `feature-documentation/agenten-zugang/`.

| Punkt | Stand |
|---|---|
| Dienst `paperless-mcp` in `docker-compose.example.yml`, Variablen in `.env.example` | ✅ |
| Regressionstests (Pinning, interner Weg, Platzhalter-Token, Embeddings aus, Host/Origin) | ✅ |
| Doku (Überblick, Rechte, Dienst mit Update-Prüfliste, Clients) | ✅ |
| Paperless: Gruppe, Benutzer, Tokens, Freigabe Bestand, Workflow | ✅ (2026-10-30, Workflow an neuen Dokumenten bestätigt) |
| Prüfung der Grenzen mit Agent-Token | ✅ bis auf Rechte setzen bei besitzerlosen Dokumenten (bewusst akzeptiert, siehe `rechte.md`) |
| Dienst auf dem NAS, Proxy-Route `paperless-mcp.nerd-wg.eu` | ✅ (401 ohne Token, Tool-Aufruf über die Kette geprüft) |
| claude.ai/Claude Desktop angebunden; Claude Code über den claude.ai-Connector; n8n, Tool-Sperren, Historie | ✅ claude.ai geprüft; Rest vom Anwender als erledigt erklärt |

## Zusatz-Feature: CI-Image-Auslieferung (ci-image-auslieferung) — umgesetzt

`git push` auf `main` → `.github/workflows/image.yml` → Scaleway-Registry. Test-Gate ist der
zentrale Build-Check aus dem Renovate-Repository plus `ruff check`; Bau nativ je Plattform,
`git-<sha7>` vor `latest`, Pfadfilter auf bildrelevante Dateien. Einziger Weg in die Registry;
`scripts/push-image.sh` entfällt. Ausrollen per Komodo wird im Repository `nas-stacks` geplant.
Doku: `feature-documentation/registry-deployment.md`.

| Punkt | Stand |
|---|---|
| IAM-Application `lector-ci` (nur Registry-Projekt), Secret `SCW_REGISTRY_SECRET_KEY` | ✅ |
| Workflow `image.yml` + Regressionstest `tests/test_image_workflow.py` | ✅ |
| Erster CI-Lauf, Registry-Index geprüft | ✅ Lauf 41253053418: `git-601a25b` = `latest`, amd64 + arm64, Schlüssel im Log maskiert |
| Push-Skript entfernt | ✅ |
| Doku (registry-deployment, README, Index) inkl. Renovate-Automerge | ✅ |
| Einmaliger manueller Pull des CI-Images auf dem NAS | ✅ vom Anwender bestätigt (2026-11-01) |
| Ende-zu-Ende 6.1: App-Commit → CI → Komodo-Auto-Update | ✅ 2026-11-01: `3a54573`, Lauf 41341701992, auf dem NAS `sha256:669a3c17…`, nur `lector` neu gestartet |
| Ende-zu-Ende 6.2: Doku-Commit löst nichts aus | ✅ `6607f1a`: kein Workflow-Lauf |
| Ende-zu-Ende 6.3: Rollback in Komodo | ☑️ ungeprüft abgehakt (Entscheidung Anwender, 2026-11-01); Ablauf in `registry-deployment.md` |

Befund aus dem ersten Lauf: `test_absolute_grenze_90_tage_trotz_frischer_nutzung` hatte eine
Race mit dem Retention-Loop des Workers (Sitzung zwischen zwei Testschritten weggeräumt);
im Test behoben.

Befund aus 6.1: Komodo sucht neue Images **nicht** im Takt von `KOMODO_RESOURCE_POLL_INTERVAL`,
sondern nur in der Prozedur „Global Auto Update“ (Standard täglich 03:00). Auf dem NAS jetzt per
Cron täglich 04:00 (`0 0 4 * * ?`; kurzzeitig alle 5 Minuten, wegen des Docker-Hub-Kontingents
zurückgenommen, Komodo-Issue #1652). Sofort ausrollen: Prozedur in Komodo von Hand starten. Der Alarm `StackAutoUpdated` kam zunächst nicht an, weil der Typ am
Alerter abgewählt war; inzwischen aktiviert. Details in `nas-stacks/komodo/README.md`.

## Zusatz-Feature: SevDesk-Export-Übersicht (sevdesk-export-uebersicht) — umgesetzt und auf dem NAS abgenommen

Die Rechnungsliste (`/invoices`) ist die Export-Übersicht: Jede Paperless-Rechnung zeigt Kontext
(IT-Consulting mit Konfidenz und Quelle), Lector-Exportstatus und SevDesk-Abgleich. Der
Belegabzug aus `GET /Voucher` ist lokal gecacht. Ein Export prüft vorab Sperren und Rückfragen,
der Tag-Weg nutzt dieselben Prüfungen. Change: `openspec/changes/archive/2026-11-02-sevdesk-export-uebersicht/`.
Doku: `feature-documentation/paperless-integration/` (neu: `sevdesk-abgleich.md`,
`kontext-einstufung.md`; aktualisiert: `sevdesk-export.md`, `sync-und-aktionen.md`,
`empfaenger-zuordnung.md`, `rechnungs-ui.md`, `README.md`) und `feature-documentation/konfiguration.md`.

| Feature | Status |
|---|---|
| Belegabzug `GET /Voucher` (Vollabruf, Mapping, Tabelle `sevdesk_vouchers`, `sevdesk_sync_state`) | ✅ |
| Abgleich sicher (Beleg-ID) und ähnlich (Betrag, Datum, Lieferant mit Score) | ✅ |
| Entscheidungen „Derselbe Beleg“ / „Anderer Beleg“ (dauerhaft über Syncs) | ✅ |
| Kontext-Einstufung „IT-Consulting“ (Empfänger → Korrespondenten-Historie → KI) | ✅ |
| KI-Batch ergänzt fehlende IT-Einschätzungen (`it_consulting_probability`) | ✅ |
| Prüfungen vor dem Export (harte Sperre, Rückfragen), Tag-Weg mit Status `review` und `dismissed` | ✅ |
| Mehrfachexport mit Ergebnisseite | ✅ |
| Belegposition mit Betrag (nur mit `SEVDESK_ACCOUNT_DATEV_ID`) | ✅ |
| Rückschrieb setzt Empfänger auf IT-Consulting (Erstexport); Nachholen fehlender Rückschriebe, ohne fremden Empfänger zu überschreiben | ✅ |
| Export-Übersicht: Filter, Mehrfachauswahl, Erhalt der Auswahl über den SSE-Refresh | ✅ |
| Abnahme auf dem NAS (Task 9.1: Deployment, erster Belegabruf, Batch, Stichprobe, Testexport) | ✅ (2026-11-02, Befund unten) |
| Beidseitiger Abgleich (SevDesk-Belege ohne Paperless-Dokument) | nicht Teil dieses Changes; Abfrage `vouchers_without_invoice()` vorbereitet, ohne Ansicht |

**Befunde gegen die echte SevDesk-API (2026-11-01, siehe `design.md`, Befund 1.1):**

- `GET /Voucher` liefert Zahlen und Status als Strings (`sumGross: "0"`, `status: "50"`), Datum
  als ISO-Zeitstempel mit Zeitzone. Das Mapping ist in `app/sevdesk.py` gekapselt.
- `limit=1000` lieferte den gesamten Bestand (306 Belege) in einem Aufruf.
- Eine Belegposition braucht in Systemversion 2.0 ein Buchungskonto (`accountDatev`), nicht
  `accountingType`. Testentwurf mit Konto 4279, `taxRate` 0, `sumGross` 1,00 und `taxRule` 10:
  HTTP 201, zurückgelesen als `sumGross` 1, danach gelöscht.
- `GET /ReceiptGuidance/forTaxRule?taxRule=10` antwortet mit HTTP 422 („TaxRule 10 is not
  supported“). Konten-IDs über `GET /ReceiptGuidance/forAllAccounts`.

**Rollback-Hinweis:** Die Vorversion kann neue Statuswerte nicht lesen (Enum-Parse). Vor einem
Image-Rollback diese Anweisung ausführen:

```sql
UPDATE paperless_invoices SET sevdesk_status='none' WHERE sevdesk_status IN ('review','dismissed');
```

Neue Spalten und Tabellen stören die alte Version nicht (Design, Migration Plan).

**Nachbesserung nach Review (Stand 2026-11-02, Code und Feature-Doku abgeglichen):**

- Belegabruf: Antwort ohne Objektliste (auch auf Folgeseiten, auch bei Nicht-Objekt-Body) ist ein
  Fehler, der Abzug bleibt unverändert. `{"objects": []}` bleibt gültig und bedeutet 0 Belege.
- Auto-Export im Tag-Weg erst nach dem ersten erfolgreichen Belegabruf. `queued`-Rechnungen werden
  bei Auto-Export in jedem Sync neu bewertet. Der Worker ruft `sync_vouchers` vor dem ersten und vor
  jedem fälligen `sync_once` auf.
- Nachholen des Rückschriebs liest das Dokument live. Ein anderer Empfänger am Dokument wird nicht
  überschrieben, die übrigen Felder, Tag und Notiz werden geschrieben (einmaliger Hinweis). Ein 404
  gilt als erledigt. Der Seiteneffekt bei Altbeständen ist damit entschärft. Datum und ein leerer
  Empfänger werden weiterhin ohne Rückfrage gesetzt.
- Neues Ereignis `write_back_failed` („Rückschrieb fehlgeschlagen“) bei Fehlern des Rückschriebs.
  Detailhinweis und Listenkennzeichen „Rückschrieb offen“, solange `written_back_at` leer ist.
- Abgleich: Für Rechnungen im Status `uncertain` sind Belege ohne Summe Kandidaten. Bestätigen setzt
  den Export. Die Route `POST /invoices/{id}/matches/{voucher_id}` antwortet mit 404, wenn kein
  offener Treffer besteht.
- Review-Kasten: „Trotzdem exportieren“ führt über `?ask=1` mit den aktuellen Gründen.
- Filter „Nicht exportiert“ verlangt Exportierbarkeit.
- Label-Vergleich einheitlich über `same_label` (Randleerraum und Groß-/Kleinschreibung).
  `SEVDESK_CONTEXT_MIN_CONFIDENCE` muss größer 0 sein.

**Bewusst unverändert:** Ein verworfener Prüffall (`dismissed`) lässt sich manuell exportieren.
Ungültige KI-Werte führen je Batch-Lauf weiterhin zu einer erneuten Anfrage (Kostenhinweis bleibt).

**Abnahme auf dem NAS (Task 9.1, 2026-11-02, per Browser):**

- **Deployment und Belegabruf:** laufen; das Buchungskonto (`SEVDESK_ACCOUNT_DATEV_ID`) ist im
  Stack gesetzt.
- **Stichprobe (rund 200 Rechnungen):** Kontext etwa je zur Hälfte IT-Consulting und nicht
  IT-Consulting, 13 ohne Einschätzung. Quelle ganz überwiegend Empfänger, in sechs Fällen die
  Korrespondenten-Historie (eindeutige Mehrheiten wie 11/11). Alle exportierten Rechnungen
  erscheinen als sichere Treffer mit der richtigen Beleg-ID. Rund 30 mögliche Dubletten,
  überwiegend vor Lector von Hand gebuchte Belege. Echte Lücken (IT-Consulting ohne Beleg)
  werden sichtbar.
- **Score:** Fehlt im SevDesk-Beleg der Lieferant, bleibt der Score bei gleichem Betrag und
  gleichem Datum bei 0,60. Solche Treffer sind fast sicher derselbe Beleg; der Anteil der
  Namensähnlichkeit sollte bei fehlendem Lieferanten neutral statt 0 zählen. Gewichte vorerst
  unverändert, Kandidat für eine Nachbesserung.
- **Widersprüche:** Einzelne Rechnungen mit privatem Empfänger liegen gebucht in SevDesk
  (Marktplatz-Händler mit abweichendem Lieferantennamen). Die Übersicht zeigt sie als mögliche
  Dublette; die Entscheidung liegt beim Nutzer.
- **KI-Einschätzung:** Für die 13 Rechnungen ohne Einschätzung einzeln ausgelöst, nicht per
  Batch (der Batch erfasst alle Dokumente ohne Empfänger, hier über 1.000). Wegen
  `RECIPIENT_LLM_AUTO_APPLY` (Standard an, ab 0,75) setzte das in 10 Fällen den Empfänger direkt
  in Paperless; 3 blieben Vorschlag unter der Schwelle. Die Zuordnungen waren plausibel.
- **Testexport:** Eine IT-Consulting-Rechnung ohne Empfänger und ohne Treffer exportiert; danach
  in Paperless Empfänger IT-Consulting, Felder SevDesk-Beleg und Exportdatum, Tag
  `sevdesk-exportiert` und Notiz mit Link. Ohne GiroCode-Status „Bereit“ (keine IBAN) ging der
  Betrag erwartungsgemäß nicht als Summe mit.
- **Nicht im Browser geprüft:** Mehrfachexport (hätte weitere echte Belege angelegt; durch
  Tests abgedeckt).

**Offen:**

- Nachholen: Zahl der betroffenen Bestandsrechnungen beim ersten Lauf ist nicht bekannt.
- Score bei fehlendem Lieferanten (siehe Befund).

## UI-Nachbesserung: Rechnungstitel und Schnellfilter-Chips (2026-11-02)

- **Behoben:** In der Rechnungsliste wurde die Titelspalte zur Buchstabensäule
  (`overflow-wrap: anywhere` erlaubte der Tabelle, den Titel auf ein Zeichen zu schrumpfen).
  Titel brechen jetzt nur zwischen Wörtern, mit Mindestbreite; die Seite nutzt ein weiteres
  Band (1440px). Mobil bleibt der Titel sichtbar (vorher blendete die allgemeine
  Spaltenregel ihn aus).
- **Neu:** Schnellfilter als Chips in allen Listen (Rechnungen, Empfänger, Dokumente:
  Zeitraum), Klick filtert sofort. Details: `feature-documentation/ui-erscheinungsbild.md`,
  Komponente in `DESIGN.md`.

## Zusatz-Feature: Paperless-Dokumentansicht (paperless-dokumentansicht) — umgesetzt, abgenommen und archiviert

Lector zeigt Paperless-Dokumente lesend (Vorschau, Metadaten, Notizen) als eigene Seite
`/paperless/{id}` und als Seitenleiste in Rechnungen, Empfänger und Dokumenten. Die bisherige
Rechnungsdetailseite ist darin aufgegangen; alte Adressen leiten weiter. Bearbeitet wird nur, was zu
Lector-Abläufen gehört (Empfänger, Rechnungsdaten, „überwiesen“, SevDesk-Export). Grenze und
Sichtbarkeit (jedes Dokument, das Lectors Token lesen darf) stehen in `PRODUCT.md`. Change:
`openspec/changes/archive/2026-11-02-paperless-dokumentansicht/` (Spec: `openspec/specs/paperless-dokumentansicht/`). Doku: `feature-documentation/paperless-integration/dokumentansicht.md`
(neu), `feature-documentation/ui-erscheinungsbild.md` (Abschnitt „Seitenleiste“), `DESIGN.md`
(Abschnitt „Seitenleiste“).

| Feature | Status |
|---|---|
| Paperless-Client: Dokumentfelder, Namenslisten, Notizen mit Verfasser (`app/paperless.py`) | ✅ |
| Namens-Cache mit 10 Minuten Lebensdauer (`app/paperless_sync.py`) | ✅ |
| Dokumentansicht als Seite `/paperless/{id}` und als Fragment | ✅ |
| Vorschau-Proxy `/paperless/{id}/preview` für jedes Dokument, Typprüfung und Frame-/CSP-Header | ✅ |
| Rechnungsdetailseite in der Dokumentansicht, alte Adresse `/invoices/{id}` leitet weiter | ✅ |
| Seitenleiste in Rechnungen, Empfänger und Dokumenten, Zustand in `?doc=` | ✅ |
| Tastatur (↑/↓, j/k, Esc, Enter) | ✅ |
| Aktionen aus der Seitenleiste per fetch ohne Neuladen, SSE-Refresh der Leiste | ✅ |
| Gesamtprüfung `uv run pytest`, `uv run ruff check .`, `graphify update .` (Task 6.3) | ✅ (966 Tests) |
| Manuelle Browser-Prüfung: Öffnen, Wechseln, Tastatur, Formulare, SSE (Tasks 4.1 bis 4.4, 5.1) | ✅ (2026-11-02) |
| Abnahme auf dem NAS nach Rollout (Task 6.4): drei Listen, Tastatur, PDF-Fokus, Aktion aus der Leiste, alter Link, 1800/1024/390 px, Dunkelmodus | ✅ (2026-11-02) |

Keine Datenmigration (`design.md`, Migration Plan). Rollback über das vorherige Image.

Offen und bewusst nicht umgesetzt:

- Die Leiste blättert am Listenende nicht auf die nächste Seite weiter.
- Die Vorschau in der Leiste misst `clamp(18rem, 60dvh, 48rem)`; der Design-Entwurf sah `flex: 1` vor.
- Folge-Change `scan-paperless-verknuepfung`: umgesetzt, siehe Abschnitt „Zusatz-Feature: Scan-Verknüpfung
  mit Paperless“ unten.

## Zusatz-Feature: Scan-Verknüpfung mit Paperless (scan-paperless-verknuepfung) — umgesetzt und abgenommen

Jeder abgelegte Vorgang hält die SHA-256 der Datei fest, die in `consume` liegt. Ein Job sucht das
Paperless-Dokument über diese Prüfsumme und verknüpft beides. Der Altbestand wird nachgeholt. Für
OCR-Vorgänge ohne gespeicherte Prüfsumme gibt es eine gekennzeichnete Ausnahme über den Dateinamen
und ein enges Zeitfenster, nur bei genau einem Treffer. Die Vorgangsansicht zeigt Lector-Status,
Verlauf, die Paperless-Ansicht oder bei fehlender Verknüpfung das lokale Original. Die Dokumente-Liste
bekommt eine Spalte „Paperless“ und den Schnellfilter „Nicht in Paperless“.

Change: `openspec/changes/archive/2026-11-03-scan-paperless-verknuepfung/` (archiviert),
Haupt-Spec `openspec/specs/scan-paperless-verknuepfung/spec.md`. Doku:
`feature-documentation/paperless-integration/scan-verknuepfung.md` (neu),
`feature-documentation/paperless-integration/dokumentansicht.md`, `feature-documentation/web-ui-sse.md`,
`feature-documentation/konfiguration.md`, `feature-documentation/datenhaltung.md` und die Index-READMEs.

| Feature | Status |
|---|---|
| Spalten an `documents` mit Migration und Index (`app/db.py`, `app/models.py`), Ereignis `paperless_linked` | ✅ |
| Ablage schreibt Prüfsumme der abgelegten Datei und `original_path`: E-Rechnung über `file_hash`, OCR über das Sandwich-PDF (`app/pipeline.py`, `app/recovery.py`, `app/decisions.py`) | ✅ |
| Suche über die Prüfsumme (`find_documents` in `app/paperless.py`), Stapel 50, Frist 24 Stunden (`app/paperless_link.py`) | ✅ |
| Altbestand: E-Rechnungen über die Prüfsumme, OCR über Dateiname und Zeitfenster, nur eindeutiger Treffer | ✅ |
| Täglicher Nachlauf 14 Tage für `not_found` mit Prüfsumme, einmaliger Nachlauf nach dem Start | ✅ |
| Task `paperless-link` im Worker, Takt `PAPERLESS_LINK_INTERVAL_SECONDS` (Standard 300), Eintrag in `/healthz` | ✅ |
| Original-Auslieferung `GET /documents/{id}/original` mit Ordnerprüfung, PDF und Bild als Vorschau, andere Formate als Download | ✅ |
| Vorgangsleiste `partials/document_panel.html` für Seite, Fragment und Seitenleiste, eingebettete Paperless-Ansicht, Rückweg `back=doc:<id>` | ✅ |
| Dokumente-Liste: Spalte „Paperless“, Schnellfilter „Nicht in Paperless“; ohne Anbindung entfallen beide | ✅ |
| Befund 1.1: Filter gegen die echte Paperless-Instanz geprüft, Ergebnis in `design.md` (D5) | ✅ (2026-11-02) |
| CSS und Badges der Verknüpfung; Impeccable-Detector ohne neue Befunde (Aufgabe 5.4, ohne Browser-Prüfung) | ✅ |
| Tests für Job, Ablage, Repository, Route, Leiste und Liste vorhanden (`tests/test_paperless_link.py`, `tests/test_scan_verknuepfung_web.py`, Erweiterungen in weiteren Testdateien) | ✅ |
| Browser-Prüfung der Leiste bei 1800 und 390 px, hell und dunkel (Aufgabe 5.4) | ✅ (2026-11-03) |
| Gesamtprüfung `uv run pytest`, `uv run ruff check .`, `graphify update .`, `openspec validate` (Aufgabe 6.2) | ✅ |
| Abnahme auf dem NAS nach Rollout (Aufgabe 6.3): frischer Scan über die Prüfsumme, Altbestand nachgeholt, Leiste für verknüpft, fehlgeschlagen und nicht gefunden, Filter | ✅ (2026-11-03) |

Keine Datenmigration außer den neuen Spalten (`design.md`, Migration Plan). Ein Rollback auf das
vorherige Image ist ohne Eingriff möglich; die zusätzlichen Spalten werden dann ignoriert.

Die Abnahme auf dem NAS (Aufgabe 6.3) ruhte, bis der Fix aus dem Change `paperless-sync-ohne-stillstand`
ausgerollt war (vorher brach die Verknüpfung während des 40-Sekunden-Stillstands des Rechnungs-Syncs ab,
siehe unten). Stand nach dem Fix: Altbestand nachgeholt, ganz überwiegend über den Dateinamen, wenige über
die Prüfsumme (E-Rechnungen), einzelne „nicht gefunden“. Abnahme am 2026-11-03 (anonymisiert):

- Drei frisch gescannte Dokumente (OCR-Weg) wurden über die Prüfsumme verknüpft, ohne Namens-Ausnahme.
  Damit ist belegt, dass Paperless die abgelegte Datei unverändert speichert und dieselbe Prüfsumme führt.
- Leiste geprüft für „verknüpft“ (eingebettete Paperless-Ansicht), „nicht gefunden“ (lokales Original als
  Vorschau) und „fehlgeschlagen“ (Verlauf aufgeklappt, Original darunter), jeweils bei 1800 und 390 px,
  hell und dunkel, ohne horizontalen Überlauf.
- Schnellfilter „Nicht in Paperless“ zeigt die zwei Vorgänge im Zustand „nicht gefunden“ und ist als aktiv
  markiert.
- Nicht im Browser geprüft: Erhalt von Verlauf und PDF bei einem SSE-Update, Download eines XML-Originals.
  Beides ist durch Tests abgedeckt.

Bewusst nicht umgesetzt: Gegenrichtung (Paperless-Dokumente ohne Lector-Vorgang), manuelle Zuordnung
nicht gefundener Dokumente, Abfrage über die Paperless-Tasks-API.

Offene Punkte aus der Umsetzung (Details und `TODO` in `feature-documentation/paperless-integration/scan-verknuepfung.md`):

- Ein Namenstreffer mit einer ID, die ein anderer Vorgang trägt, wird verworfen. Das Design beschreibt ihn
  als mehrdeutig. Welches Verhalten gilt, ist offen.
- Bei 2 bis 5 Prüfsummentreffern bleibt ein Vorgang `pending` und wird ohne Ende erneut gesucht.
- Nach einem Neustart werden alle `not_found`-Vorgänge einmal erneut gesucht, auch ältere als 14 Tage.
- Ein Wiederholversuch nach der Ablage kann eine zweite Datei in `consume` erzeugen.

## Rechnungs-Sync ohne Stillstand (Change paperless-sync-ohne-stillstand) – umgesetzt und abgenommen

**Ursache:** Der Rechnungs-Sync lief synchron im einzigen Prozess. Bei jedem Lauf wurde jede der rund 800
Rechnungen mit eigenem Commit neu geschrieben, weil `last_synced_at` bei jedem Aufruf einen neuen Wert
bekam, auch ohne Änderung. Alle fünf Minuten reagierte Lector dadurch rund 40 Sekunden lang nicht:
Seitenaufrufe und `/healthz` hingen, und die gleichzeitig laufende Scan-Verknüpfung brach mit
Zeitüberschreitung ab. Aufgefallen ist es bei der Abnahme der Scan-Verknüpfung. Der Fehler besteht seit
Einführung des Syncs. Zweimal reproduziert; die Zeit je Commit auf dem NAS ist nicht direkt gemessen.

**Fix:**

- Vergleich vor dem Schreiben: Eine Rechnung wird nur geschrieben, wenn sie neu ist oder sich Titel,
  Korrespondent, Rechnungsdatum, Empfänger oder Beleg-Vermerk ändern. Unveränderte Rechnungen erzeugen
  weder Schreibzugriff noch Live-Signal.
- Gesammeltes Schreiben: `upsert_invoices` schreibt die Änderungen eines Schritts in einer Transaktion mit
  einem Commit. Der Sync sammelt zuerst, schreibt danach und läuft in den Folgeschritten wie bisher weiter.
- `last_synced_at` bedeutet jetzt „zuletzt geändert“ und heißt in der Anzeige „Zuletzt geändert“. Keine
  Schemaänderung.
- Zeitmessung: eine INFO-Zeile je Lauf mit geprüften, neuen und geänderten Rechnungen und den Dauern je
  Schritt, ohne Titel oder Namen.
- Das Log der Scan-Verknüpfung nennt bei Abbruch den Fehlertyp.
- Doppelte Dokumente aus der Paginierung (verschobene Seiten) werden vor dem Schreiben entfernt; im
  Stapel gilt das erste Vorkommen einer `paperless_id` (Befund aus dem Review).

Doku: `feature-documentation/paperless-integration/sync-und-aktionen.md`,
`feature-documentation/paperless-integration/rechnungs-ui.md`,
`feature-documentation/paperless-integration/scan-verknuepfung.md`. Rollback: Revert des Commits, die Daten
bleiben kompatibel.

**Abnahme (02.11., Aufgabe 4.3):** Nach dem Rollout `/healthz` 12 Minuten lang alle 15 s abgefragt (zwei
Sync-Takte, 48 Messungen): höchste Antwortzeit rund 0,3 s einschließlich Messaufwand, vorher rund 40 s je
Takt. Logzeile eines Laufs ohne Änderung: rund 700 Rechnungen geprüft, 0 geändert, Rechnungsschritt rund 1 s
einschließlich Abruf aus Paperless, Belegabgleich unter 0,2 s. Der erste Lauf nach dem Update meldete einige
geänderte Rechnungen (einmaliger Abgleich). Die Scan-Verknüpfung lief ohne Abbruch mit vollen Stapeln und
hat den Altbestand abgearbeitet. Die Abnahme der Scan-Verknüpfung (Aufgabe 6.3) kann fortgesetzt werden.

**Erledigt:** Der bekannte Punkt zum geleerten Korrespondenten (Einzelabruf schlägt fehl) ist im Change
`korrespondent-bei-aufloesungsfehler-behalten` behoben, siehe unten.

## Korrespondent bleibt bei nicht auflösbarem Namen (Change korrespondent-bei-aufloesungsfehler-behalten) – umgesetzt und abgenommen

**Ursache:** Scheiterte die Auflösung eines Korrespondentennamens (ID fehlt in der je Lauf geladenen Karte und
der Einzelabruf schlägt fehl), lieferte `_correspondent_name` `None`. Der Rechnungs-Sync leerte den gespeicherten
Korrespondenten. Seit `paperless-sync-ohne-stillstand` fiel das zusätzlich als Änderung mit `synced`-Ereignis
und Live-Signal auf.

**Fix:**

- `_correspondent_for_sync` in `app/paperless_sync.py` unterscheidet „kein Korrespondent“ (`None`) von „nicht
  auflösbar“ (`_UNSET`). Jede Ausnahme des Einzelabrufs, auch HTTP 404, gilt als nicht auflösbar und wird als
  Warnung geloggt.
- `_UNSET` in `InvoiceUpsert.correspondent` lässt das Feld in Vergleich und `UPDATE` weg. Neue Rechnungen werden
  ohne Korrespondent angelegt; ein späterer Lauf trägt den Namen nach.
- Der Korrespondent allein löst kein Schreiben, kein `synced`-Ereignis und kein Live-Signal aus. Hat das Dokument
  keinen Korrespondenten, wird das Feld wie bisher geleert.
- GiroCode-Kreditor und Empfänger-Vorschlag verhalten sich unverändert („kein Name“), loggen die Warnung aber ebenfalls.

**Tests:** 13 neue Tests, Suite 1089 grün.

Doku: `feature-documentation/paperless-integration/sync-und-aktionen.md`. Keine Migration, keine neue Konfiguration.
Rollback: Revert des Commits.

**Abnahme (04.11.):** Nach dem Rollout `/healthz` fünf Minuten lang alle 10 s abgefragt (ein 502 während des
Neustarts, danach durchgehend 200). In der Rechnungsliste ist bei allen 200 Rechnungen der Korrespondent gefüllt.
Seit dem Rollout kein neuer Verlaufseintrag; der einzige Eintrag des Tages stammt von einer vorher neu angelegten
Rechnung. Der Fehlerfall selbst (Einzelabruf scheitert) ist im Betrieb nicht gezielt auslösbar und durch Tests abgedeckt.

## Bildebene in Farbe (Change `sichtbare-ebene-in-farbe`) — in Umsetzung

**Problem:** Dokumente auf dem OCR-Weg kamen in Graustufen bei Paperless an. Dasselbe aufbereitete Bild
(Deskew + CLAHE-Graustufen) ging an Document AI und als sichtbare Ebene ins Sandwich-PDF. Stempel, farbige
Logos, blaue Unterschriften und Textmarker gingen im Archivbild verloren.

**Lösung:** `preprocess_page` liefert ein Bildpaar `PreparedPage(visible, ocr)`. Der Deskew läuft einmal und
gilt für beide Bilder, damit der Textlayer deckungsgleich bleibt. `visible` ist das Original in Farbe, nur
schieflagenkorrigiert, und geht ins PDF. `ocr` erhält bei `PREPROCESS_CONTRAST` Graustufen + CLAHE und geht nur
an die OCR-Engine. `PREPROCESS_CONTRAST` wirkt damit nur noch auf die OCR-Eingabe. Der Chunk-Fingerabdruck
bleibt unverändert, weil die OCR-Eingabe bitgleich bleibt; bewahrte Blockergebnisse bleiben gültig.

**Bewusste Abweichung vom PRD §3.1:** Dort steht „(vorverarbeitetes) Originalbild als sichtbare Ebene“.
Umgesetzt ist: Original in Farbe, nur Deskew. Kontrast und Graustufen gelten nur für die OCR-Eingabe.

**Auswirkung:** Ergebnis-PDFs mit farbigen Vorlagen werden größer (die verlustfreie Einbettung bleibt).
Blasse Scans wirken im Archiv blasser als bisher; die Suche hängt am Textlayer, nicht am Bildkontrast.

**Offen:**

- Größenvergleich vorher/nachher an echten Scans (farbig, grau, Handyfoto) steht noch aus. Er wird in der
  Abnahme gemessen und hier nachgetragen.
- Bereits importierte Dokumente in Paperless bleiben grau. Eine Nachverarbeitung ist nicht vorgesehen.

Doku: `feature-documentation/bildvorverarbeitung.md`, `feature-documentation/sandwich-pdf.md`.

## Bildebene ohne Schieflagenkorrektur (Change `deskew-entfernen`) — in Umsetzung

**Problem:** Die lokale Schieflagenkorrektur (`cv2.minAreaRect` über alle Textpixel) hat gerade Seiten verdreht.
Paperless #1613, ein E-Mail-Ausdruck, ist auf Seite 1 sichtbar schief. Bei Seiten ohne rechteckigen Textblock
(Kopfzeilen oben links, mittiges Logo, eingerückte Kurzzeilen) meldete der Schätzer einen Winkel: eine nachgebaute
Seite im selben Layout ergab 20,7°, eine Fließtextseite 0°.

**Entscheidung:** Lector dreht Seiten nicht mehr, weder um kleine Winkel noch um 90°/180°/270°. Schätzer,
`PREPROCESS_DESKEW` und deren Tests entfallen. Die Eingangswege (Profi-Scanner, iOS-App mit VisionKit, digitale PDFs)
liefern bereits gerade Seiten. `visible` ist das gerenderte Seitenbild unverändert in Farbe; `ocr` erhält bei
`PREPROCESS_CONTRAST` Graustufen + CLAHE. Beide Bilder haben dieselbe Geometrie.

**Bewusste Abweichung vom PRD §3.1:** Die Schieflagenkorrektur entfällt ersatzlos. Die Vorverarbeitung beschränkt
sich auf die Kontrastanpassung für die OCR-Eingabe.

**Auswirkung:**
- Ein noch gesetztes `PREPROCESS_DESKEW` wird ignoriert. Der Dienst startet normal.
- Der Chunk-Fingerabdruck enthält den Deskew-Schalter nicht mehr. Bewahrte Blockergebnisse aus der Zeit vor dem
  Update werden einmalig nicht wiederverwendet; deren Seiten gehen erneut an Document AI.
- Schief eingehende Seiten (z. B. Handyfoto ohne App) bleiben schief. Der Textlayer liegt dennoch über dem Text.
- Bereits an Paperless übergebene, schief gedrehte Dokumente wie #1613 werden nicht nachverarbeitet. Das Original
  lässt sich erneut einwerfen.

**Offen:**
- Abnahme auf dem NAS: Image ausrollen, das Original von #1613 aus `processed` erneut einwerfen und in Paperless
  prüfen, dass Seite 1 gerade ist und die Textmarkierung sitzt. Danach das schiefe Dokument ersetzen.
- `PREPROCESS_DESKEW` optional aus der NAS-Compose-Datei entfernen.

Doku: `feature-documentation/bildvorverarbeitung.md`, `feature-documentation/sandwich-pdf.md`,
`feature-documentation/chunk-teilergebnisse.md`, `feature-documentation/konfiguration.md`.

## Anmeldung über die KIT-Plattform (Change `plattform-anmeldung`) — im Einsatz, abgenommen und archiviert

Neuer Modus `AUTH_MODE=oidc`: Lector meldet über Authentik (`login.krinke-it.cloud`, Client
`lector`) an, per Authorization Code + PKCE, und behält eigene Sitzungen. Die App meldet sich über
das Anmeldefenster des Systems an (Einmalcode, URL-Schema `me.krinke.lector`). `paperless` bleibt
als Rückfall bis zur Abnahme. Entscheidungen: `openspec/changes/plattform-anmeldung/design.md`,
Doku: `feature-documentation/plattform-anmeldung.md`.

**Stand (2026-12-20):** Server und App umgesetzt (pytest 1227, iOS-Tests grün), PR #32 gemerged,
Image `git-cdfdeb7` läuft auf dem NAS mit `AUTH_MODE=oidc`. Plattformseite fertig (kit-platform
PR #49). Build 0.1.0 (3) ist zu TestFlight hochgeladen.

**Abnahme im Browser (Chrome, 2026-12-20):** Anmeldung per SSO ohne Schleife, Rücksprung auf eine
Detailseite, Live-Strom, Abmelden zur Authentik-Abmeldeseite und erneute Anmeldung bestätigt. Der
Aufruf über `http://10.51.25.51:8001` leitet auf die öffentliche Adresse; Passwort-Login antwortet in
`oidc` mit 404. **Rückfall:** Wechsel auf `paperless` und zurück beendet jeweils die Sitzungen (D6).

**Abnahme auf dem iPhone (2026-12-20):** mit Build 0.1.0 (3) durch Sascha bestätigt. Die übrigen Browser-Prüfungen (Safari, Firefox, Upload, Aktion, Konto ohne `admin`) entfallen auf seine Entscheidung. Change archiviert als `2026-12-20-plattform-anmeldung`; Folge-Change `paperless-anmeldung-entfernen` ist angelegt (Proposal).

## Paperless-Anmeldung entfernt (Change `paperless-anmeldung-entfernen`) — im Einsatz, abgenommen und archiviert

`AUTH_MODE` kennt nur noch `none` und `oidc`; `paperless` verhindert den Start mit Hinweis auf
`oidc`. Entfernt: Passwortformular und `POST /login`, `POST /api/v1/login`, `LoginThrottle`, die
Passwort-Prüfung gegen Paperless (`obtain_token`) und in der App das Anmeldeformular. Übrig
gebliebene Sitzungen aus der Paperless-Anmeldung löscht der Start. Die Paperless-Integration über
`PAPERLESS_TOKEN` ist unverändert.

**Stand (2026-12-20):** pytest 1153 grün, `ruff` sauber; iOS LectorTests 160 und AnmeldungUITests 7
grün, Release-Build ok. Review ohne wichtige Befunde. PR #35 gemerged, Image `9f458b6` läuft auf dem NAS
(`/api/info` `oidc`, `POST /api/v1/login` 401, `POST /login` 405, Browser-Anmeldung per SSO).
Build 0.1.0 (4) am 2026-12-20 zu TestFlight hochgeladen und von Sascha auf dem iPhone bestätigt.
Change archiviert als `2026-12-20-paperless-anmeldung-entfernen`.

## Rückfluss aus dem JAC-Fork (Change `fork-rueckfluss`) — im Einsatz

Drei kleine Fehlerbehebungen aus dem JAC-Fork (Herkunft in den Docstrings vermerkt):
Dateiname aus `Content-Disposition` (`filename*` vor `filename`, Ersatzname `<id>.bin`; betrifft den
SevDesk-Beleg-Upload und die E-Rechnungs-Erkennung per `.xml`), `OcrPermanentError` (Document AI
`InvalidArgument` führt sofort zu `failed`, ohne Wiederholversuche; übrige Fehler bleiben
wiederholbar) und Ortszeit über `app/zeit.py` mit `tzdata` als Laufzeitabhängigkeit (kein
`astimezone()` ohne Zone mehr in `app/`, Anzeigen und Verlaufsmeldungen in Zone aus `TZ`).

**Stand:** pytest 1178 grün, `ruff` sauber. Offen: Rollout (Merge, Image-Build, Komodo) und die
Prüfung, ob eine Uhrzeit im Verlauf der Ortszeit entspricht; Uhrzeiten können nach dem Rollout um
ein bis zwei Stunden springen, falls sie bisher in UTC standen.

**Rollout (2026-12-21):** Image aus Merge `f043115` (PR #37) läuft auf dem NAS, `/healthz` 200. Die
Uhrzeiten waren schon vorher in Ortszeit (unverändert nach dem Rollout); `tzdata` sichert das jetzt
unabhängig vom Basis-Image ab.

## Archiv aller Paperless-Dokumente (Change `dokument-archiv`) — im Einsatz

Neuer Bereich **Archiv** (`/archiv`, nur mit Paperless-Anbindung): alle lesbaren Paperless-Dokumente mit
Volltextsuche, Filtern (Korrespondent, Dokumenttyp, Tags alle, Zeitraum), Sortierung, Seiten (50) und
Seitenleiste wie in den übrigen Listen; Einträge aus Lector-Vorgängen tragen den Link „Aus Lector“.
Die Navigation heißt jetzt **Eingang** (frühere „Dokumente“, Adresse `/` unverändert) und **Archiv**.
Paperless filtert, sortiert und zählt; es gibt keinen Spiegel in SQLite. Doku:
`feature-documentation/paperless-integration/archiv.md`. Die Anpassung von `PRODUCT.md` und `CLAUDE.md`
(Task 3.1) und der Rollout (3.3) sind separat.

**Stand:** pytest 1200 grün (20 neue in `tests/test_archiv.py`), `ruff` sauber. Offen: Rollout (Merge,
Image-Build, Komodo) und Sichtprüfung im Browser (Hell/Dunkel, Handybreite). Hinweis: Der Rücksprunglink
„← Alle Dokumente“ in der Vorgangsansicht trägt noch den alten Namen.

Bekannt: Wie die Empfänger-Liste lädt das Archiv bei jedem Live-Ereignis die aktuelle Seite neu aus
Paperless (auch mit Volltextsuche). Bei großen Beständen ggf. auf reines Nachladen der
Seitenleiste umstellen. Die Sichtprüfung in Hell- und Dunkelmodus und auf Handybreite steht mit dem
Rollout an.

**Rollout (2026-12-21):** Image aus Merge `3a6b985` (PR #39) läuft. Archiv mit 1653 Dokumenten,
Suche mit Zeitraum, Seitenleiste mit Vorschau sowie Hell- und Dunkelmodus geprüft. Fast alle
Dokumente stammen aus Lector-Vorgängen (Hinweis „Aus Lector“). Die beiden Darstellungsfehler sind behoben (PR #41, Commit `d4d075b`): Auf Handybreite ragte die Korrespondenten-Auswahl über den Rand und die Tabelle scrollte seitlich; auf breiten Fenstern war die Titelspalte zugunsten der Tags zu schmal.

## Zusatz-Feature: Metadaten-Pflege (metadaten-pflege) — im Einsatz

Lector bearbeitet in der Dokumentansicht Titel, Datum, Korrespondent, Dokumenttyp, Tags und Archivnummer (ASN) eines Paperless-Dokuments. Notizen lassen sich hinzufügen und löschen, Dokumente in den Papierkorb von Paperless verschieben. Neue Stammdaten entstehen beim Bearbeiten ohne automatische Zuordnung. Parallele Änderungen in Paperless erkennt Lector über den Änderungszeitpunkt und speichert dann nicht. Grenze in `PRODUCT.md`. Change: `openspec/changes/archive/2026-12-21-metadaten-pflege/`. Doku: `feature-documentation/paperless-integration/metadaten-pflege.md`.

Datenbank: neue Spalte `documents.paperless_deleted_at` (nullable, per ALTER TABLE beim Start), neues Ereignis `paperless_deleted`. Ältere Versionen ignorieren die Spalte. Rollback über das vorherige Image.

| Feature | Status |
|---|---|
| Felder bearbeiten, nur geänderte Felder per PATCH (`save_metadata`) | ✅ |
| Konflikterkennung über `modified` (409 mit aktuellem Stand) | ✅ |
| Neue Stammdaten anlegen ohne Zuordnung (`matching_algorithm` 0), Hervorhebung im Formular | ✅ |
| Notizen hinzufügen und löschen mit Rückfrage | ✅ |
| Löschen in den Papierkorb, lokale Bezüge aufräumen (`forget_paperless_document`), Dublettenprüfung ignoriert gelöschte Vorgänge | ✅ |
| Routen `/paperless/{id}/metadaten`, `/notizen`, `/loeschen` nur mit Paperless-Anbindung | ✅ |
| Abgleich der Doku mit dem Code und Testlauf: pytest 1275 grün, `ruff check` sauber; Review-Befunde (Refresh nach Formularfehler, Konflikt nur für geänderte Felder, ASN-Vorabprüfung, 404 beim Löschen, Datumsformat) behoben | ✅ |
| Rollout (PR #42, Image aus `a3b50d1`, Komodo); Paperless 3.6.2, Token-Nutzer mit allen nötigen Rechten | ✅ |
| Abnahme im Browser mit Testdokument (Bearbeiten, neuer Tag, Konflikt, Notizen, Löschen aus der Seitenleiste); doppelter Konflikt-Satz und Archiv-Zähler nach dem Löschen nachgebessert | ✅ |

Offen und bewusst nicht umgesetzt:

- Umbenennen, Löschen und Zusammenführen von Stammdaten. Das Zusammenführen folgt mit `korrespondenten-zusammenfuehren`.
- Custom Fields außer Lectors eigenen bleiben lesend. Regeln und Berechtigungen bleiben in Paperless.
- Papierkorb: Paperless leert ihn nach `PAPERLESS_EMPTY_TRASH_DELAY` Tagen (Standard 30). Fehlerverhalten im Schreibpfad steht in der Feature-Doku.

## Zusatz-Feature: App-Schnittstelle für den Alltag (app-schnittstelle-alltag) — im Einsatz

Die App-Schnittstelle unter `/api/v1/` bekommt die Paperless- und Rechnungsfunktionen für den Alltag: Funktionsauskunft (`GET /api/v1/features`), Archiv und Dokumentansicht mit Vorschau und Original, Metadaten-Pflege, Notizen, Löschen, Empfänger einschließlich KI-Vorschlag, Rechnungsliste und -detail mit Zahldaten, „überwiesen“ sowie SevDesk-Export und Belegabgleich. Dazu kommen ein optionales `details`-Objekt im Fehlerformat, 502 `paperless_unavailable` bei Paperless-Ausfall, 404 `feature_disabled` und das SSE-Token `pl:<id>`. Die Fachlogik bleibt in `PaperlessSync`; die Routen übersetzen nur.

Change: `openspec/changes/app-schnittstelle-alltag/`. Doku: `feature-documentation/app-schnittstelle.md`.

| Feature | Status |
|---|---|
| Fehlerformat um `details`, 502 `paperless_unavailable` und 500 `internal_error` unter `/api/` (`app/api.py`) | ✅ |
| `GET /api/v1/features` und Bereichs-Abhängigkeiten mit 404 `feature_disabled` | ✅ |
| Dateihilfen nach `app/dateiauslieferung.py` ausgelagert | ✅ |
| Archiv, Stammdaten, Dokumentansicht, Vorschau und Original (`app/api_paperless.py`) | ✅ |
| Metadaten-PATCH mit Fehlerabbildung (403, 409, 422) | ✅ |
| Notizen anlegen und löschen, Dokument löschen | ✅ |
| Empfänger: Liste, Setzen, KI-Vorschlag | ✅ |
| Rechnungen: Liste, Detail, Zahldaten, „überwiesen“ (`app/api_invoices.py`) | ✅ |
| Rechnungen: SevDesk-Export, Belegabgleich, Stand und Abruf | ✅ |
| SSE-Token `pl:<id>` über `Repository.notify_paperless` bei Metadaten, Notiz und Löschen | ✅ |
| Doku `feature-documentation/app-schnittstelle.md` (Endpunkte, Beispiele, Fehlercodes) | ✅ |
| Gesamte Suite (1373 grün), `ruff` sauber, Review des Diffs; Befunde behoben (Filter „offen“ vor der 200er-Grenze, GiroCode-Text nur bei zulässigem Betrag in EUR, `orig` beim PATCH vollständig, öffentliche `master_data()`, 404 für unbekanntes Dokument) | ✅ |
| Rollout (PR #44, Image aus `9363b08`) und Stichprobe aller Lese-Endpunkte über eine angemeldete Sitzung; Archiv-Treffer identisch zum Web | ✅ |

Offen und bewusst nicht entschieden:

- Die Rechnungsliste hat kein Paging: Bei mehr als 200 Treffern meldet sie `truncated`. Im Bestand sind über 200 Rechnungen nicht als überwiesen markiert, die App sieht mit „offen“ daher nur die neuesten 200. Paging oder ein engerer Filter ist im Change `ios-alltag` erledigt: Die Rechnungsliste blättert mit `limit` und `offset`.
- `error_message` und `review_reason` im Rechnungsdetail gehen unmaskiert hinaus, wie im Web für denselben angemeldeten Nutzer (entschieden 2026-12-21).
- Empfänger-Änderungen melden sich weiter mit `rec:<id>` (Paperless-ID); `pl:<id>` kommt von Metadaten, Notizen und Löschen.

## Zusatz-Feature: iOS im Alltag (ios-alltag) — abgeschlossen

Die iOS-App bekommt die Alltagsbereiche: Reiter Archiv, Rechnungen und Empfänger (je nach Funktionsauskunft des Dienstes), Dokumentansicht mit Bearbeiten (Konfliktschutz), Notizen und Löschen, Rechnungen mit GiroCode und „überwiesen“, SevDesk-Export und Belegabgleich, Empfänger mit KI-Vorschlag, der Sprung vom Vorgang zum Paperless-Dokument und die Live-Aktualisierung über eine einzige Verbindung. Change: `openspec/changes/ios-alltag/`. Doku: `feature-documentation/ios-app/` (`bereiche.md`, `archiv-und-pflege.md`, `rechnungen-und-sevdesk.md`, `empfaenger-und-vorgang.md`).

| Gruppe | Inhalt | Status |
|---|---|---|
| 1 | Server: `limit` und `offset` für `/api/v1/invoices`, Paperless-Bezug im Vorgang (`paperless_id`, `paperless_link`), `app-schnittstelle.md` | ✅ |
| 2 | App-Grundlagen: Fehler mit `details`, DTOs und Aufrufe, `AlltagsFehler`, `BereichsModell`, `LiveZentrale`, Reiter in `HauptAnsicht`, `DateiBetrachter` | ✅ |
| 3 | Archiv und Dokument: Liste, Dokumentansicht, Bearbeiten mit Konfliktschutz, Notizen, Löschen | ✅ |
| 4 | Rechnungen und SevDesk: Liste mit Blättern, GiroCode, Zahldaten, „überwiesen“, Export, Belegabgleich | ✅ |
| 5 | Empfänger und Vorgang: Empfängerliste mit KI-Vorschlag, Vorgangsdetail mit Paperless-Bezug und Original | ✅ |
| 6.1 | Dokumentation: Seiten unter `feature-documentation/ios-app/`, `ios/README.md`, dieser Abschnitt | ✅ |
| 6.2 | Vollständiger Prüflauf: Unit-Tests, UI-Tests, Release-Build ohne Warnungen, `uv run pytest`, `uv run ruff check` | ✅ |
| 6.3 | Rollout Server: PR, Merge nach Freigabe, Deploy über Komodo, Stichprobe der neuen Parameter | ✅ (2026-12-22) |
| 6.4 | TestFlight: Build-Nummer erhöhen, Archiv, Upload nach Freigabe, Geräteabnahme (`abnahme.md` um die Alltag-Bereiche ergänzen) | Build 0.1.0 (5) aus TestFlight, Geräteabnahme von Sascha bestätigt | ✅ (2026-12-22) |

**Rollout (2026-12-22):** Image aus Merge `fe1180b` (PR #46) über das Plattform-Komodo (`komodo.krinke-it.cloud`, Stack `paperless-ngx-stack`, Service `lector`) ausgerollt; Pull und Deploy erfolgreich. Stichprobe über eine angemeldete Sitzung: `/api/v1/invoices?open=true&limit=100&offset=0` und `…&offset=100` liefern je 100 Rechnungen ohne Überschneidung, `offset` und `limit` werden zurückgemeldet, `truncated` ist gesetzt; `limit=500` wird auf 200 begrenzt. `/api/v1/documents` liefert `paperless_id` und `paperless_link` (49 von 50 Vorgängen mit Paperless-Bezug).

Testzahlen: iOS: 320 Unit-Tests und 40 UI-Tests grün, Release-Build ohne Warnungen; Server: pytest 1378 grün, ruff sauber (2026-12-22)

Hinweise:

- Das Blättern der Rechnungsliste erledigt den Punkt „Kandidat für `ios-alltag`“ aus `app-schnittstelle-alltag` (Gruppen 1 und 4.1).
- Die Server-Ergänzungen sind additiv. Alte App-Versionen laufen weiter (`design.md`, Migrationsplan).
- Nicht Teil dieses Changes (`proposal.md`): Sammelaktionen aus der Web-Übersicht, Korrespondenten zusammenführen (`korrespondenten-zusammenfuehren`), Zwischenspeicher ohne Netz, eigenes iPad-Layout.

## Zusatz-Feature: Korrespondenten zusammenführen (korrespondenten-zusammenfuehren) — abgeschlossen

Lector findet Korrespondenten-Dubletten in Paperless, zeigt sie als Kandidatengruppen und führt die gewählten Einträge nach Rückfrage zusammen. Jede Zusammenführung ist protokolliert und lässt sich rückgängig machen. Change: `openspec/changes/korrespondenten-zusammenfuehren/`. Doku: `feature-documentation/paperless-integration/korrespondenten-zusammenfuehren.md`.

| Gruppe | Inhalt | Status |
|---|---|---|
| 1 | Paperless-Zugriff: Korrespondenten mit Zählern und Einstellungen lesen, Sammeländerung mit Warten auf den Paperless-Auftrag, Anlegen und Löschen (D1) | ✅ |
| 2 | Kandidaten: Namensvergleich, KI-Bewertung (`FEATURE_CORRESPONDENT_LLM`, `CORRESPONDENT_LLM_MODEL`), gemeinsame HTTP-Hilfe mit `recipient_llm.py` (D3, D4) | ✅ |
| 3 | Speicherung, Zusammenführen, Protokoll, Rückgängig und Merkliste „kein Duplikat“ (D2, D5, D7, D8) | ✅ |
| 4 | Weboberfläche unter `/archiv/korrespondenten`, Template, Web-Tests und Doku (D6, D9) | ✅ |
| 5 | Rollout (PR, Image, Komodo, Token-Rechte prüfen) und Abnahme mit dem Nutzer | Rollout und Abnahme ✅ (2026-12-22) |

Hinweise:

- Der Schalter `FEATURE_CORRESPONDENT_LLM` ist ohne Angabe an, sobald `ANTHROPIC_API_KEY` gesetzt ist (Entscheidung 2026-12-22). Ohne Schlüssel oder mit `false` läuft nur der lokale Namensvergleich.
- Vor dem ersten echten Zusammenführen prüfen, dass Lectors Paperless-Token Korrespondenten löschen und Dokumente per Sammeländerung ändern darf (Gruppe 5). Ein fehlendes Recht zeigt Lector als „In Paperless fehlt die Berechtigung (403)“.
- Gelöschte Korrespondenten verlieren in Paperless ihre Zuordnungsregeln und fallen aus Workflows und gespeicherten Ansichten heraus. Rückgängig legt sie mit neuen IDs wieder an; Paperless-Regeln mit alter ID sind dann in Paperless neu zu setzen.
- Tags und Dokumenttypen zusammenführen, Schnittstelle unter `/api/v1` und iOS-App sind Folgeschritte und nicht Teil dieses Changes.
- **Rollout (2026-12-22):** Image aus Merge `fd80fad` (PR #51) über Komodo ausgerollt. Erste Suche auf dem NAS mit KI-Bewertung: 4 Kandidatengruppen, darunter „Jacques Wein-Depot“ (35) und „Jacques' Wein-Depot“ (74) mit Urteil „gleich“ (97 %). Die Rückfrage bietet das Ausführen an, Lectors Paperless-Nutzer ist also Superuser. Sichtprüfung bei 1440 und 390 px, hell und dunkel, ohne Befund. Zusammengeführt wurde dabei noch nichts.
- **Abnahme (2026-12-22):** Von Sascha bestätigt: Die Kandidatengruppen ließen sich sinnvoll zusammenführen.
- **Befund im Bestand:** Einige Korrespondenten-Namen in Paperless enthalten Begründungstext eines KI-Werkzeugs (etwa „ADN Wait, let me reconsider … API“). Lector zeigt sie unverändert; Umbenennen bleibt in Paperless.
- Der Change ist noch nicht archiviert (`openspec archive korrespondenten-zusammenfuehren -y` nach Gruppe 5).

## Zusatz-Feature: Stammdaten zusammenführen (stammdaten-zusammenfuehren) — im Einsatz

Lector führt Korrespondenten, Dokumenttypen und Tags zusammen, mit demselben Ablauf wie bei Korrespondenten: Kandidaten per Namensvergleich und optionaler KI-Bewertung, Rückfrage, Protokoll und Rückgängig. Auslöser ist der Befund, dass in Paperless 8 von 85 Tags Begründungstext eines KI-Werkzeugs im Namen tragen. Change: `openspec/changes/archive/2026-12-23-stammdaten-zusammenfuehren/`. Doku: `feature-documentation/paperless-integration/stammdaten-zusammenfuehren.md`.

| Gruppe | Inhalt | Status |
|---|---|---|
| 1 | Paperless-Zugriff je Art: Einträge mit Einstellungen und Rechten lesen, Sammeländerung mit Warten auf den Paperless-Auftrag, Anlegen und Löschen (D2) | ✅ |
| 2 | Dienst verallgemeinert: Tabellen mit Spalte `kind` und Übernahme des bisherigen Suchlaufs, geschützte Einträge, Tag-Regeln (Unter-Tags, Posteingang, Ober-Tags), Rückgängig für Tags (D1, D3–D5, D7) | ✅ |
| 3 | Kandidaten und KI je Art: Namensvergleich ohne Rechtsformen bei Tags und Dokumenttypen, KI-Prompt je Art (D6) | ✅ |
| 4 | Weboberfläche nach D8 mit Reitern und Weiterleitung der alten Adressen; Doku (D8, Aufgabe 4.3) | ✅ |
| 5 | Rollout (PR, Image, Komodo), Token-Rechte für Tags und Dokumenttypen prüfen, Abnahme mit dem Nutzer | ✅ (Rollout 2026-12-23, PR #54 und #55; Abnahme 2026-12-23) |

**Rollout (2026-12-23):** Image aus Merge `8719cfc` (PR #54) über Komodo ausgerollt. Die alte Adresse `/archiv/korrespondenten` leitet weiter. Die Tag-Suche mit KI-Bewertung liefert 19 Kandidatengruppen, darunter die Tags mit Begründungstext (etwa „erikaweg ⏎ New tag suggestion: …“ zu „erikaweg“). Die geschützten Tags sind gekennzeichnet. Sichtprüfung bei 1440 und 390 px, hell und dunkel. Zwei Befunde sind behoben: Das Urteil heißt bei Tags und Dokumenttypen „Wahrscheinlich dasselbe“ statt „… Organisation“, und die Reiterleiste bricht auf dem Handy nicht mehr um.

**Abnahme (2026-12-23):** Auf Wunsch des Nutzers im Browser durchgeführt. Zuerst „medikament ⏎ New tag suggestion: labor“ in „medikament“ zusammengeführt und rückgängig gemacht: Das Tag kam mit neuer ID zurück, das Dokument wurde zurückgehängt. Danach erneut zusammengeführt. Insgesamt 12 Zusammenführungen mit 24 weggefallenen Tags, deren Name Begründungstext eines KI-Werkzeugs enthielt (etwa „erikaweg ⏎ New tag suggestion: …“, „berufliches ⏎ …“, „rewe ⏎ Wait“, „not REWE. Let me reconsider. ⏎ lebensmittel“). Die im Namen genannten Vorschläge (etwa „familienzuschlag“, „krankenversicherung“) sind damit weg; die betroffenen Dokumente stehen im Protokoll. Offen gelassen, weil das Ziel nicht eindeutig ist: „this is EDEKA“ (KI schlägt „rewe“ vor) und „mentioning imports“ (zu „exports“, KI unsicher). Als verschieden bewertete Gruppen (etwa „pkv“/„krankenversicherung“) bleiben der Entscheidung des Nutzers überlassen.

Hinweise:

- Erster Anwendungsfall war die Bereinigung der Tags mit Begründungstext im Namen (Aufgabe 5.2, erledigt).
- Der Schalter `FEATURE_CORRESPONDENT_LLM` gilt jetzt für alle drei Arten. Es gibt keine neue Variable.
- Die alte Adresse `/archiv/korrespondenten` leitet auf den Bereich Korrespondenten weiter (im Einsatz geprüft).

## Zusatz-Feature: Zahlart erkennen (zahlart-erkennen) — im Einsatz, abgenommen 2026-12-24

Lector erkennt je Rechnung die Zahlart (Überweisung, Lastschrift, Karte/PayPal, bereits bezahlt oder unbekannt) und das Fälligkeitsdatum. Beides steht als Felder „Zahlart“ und „Fällig am“ in Paperless, damit der Finanz-Agent sieht, welche Rechnungen noch zu überweisen sind. Die Erkennung ist regelbasiert und ohne KI. Change: `openspec/changes/zahlart-erkennen/`. Doku: `feature-documentation/paperless-integration/zahlart.md`.

| Gruppe | Inhalt | Status |
|---|---|---|
| 1 | Erkennung in `app/zahlart.py` (E-Rechnung, Textregeln, Fälligkeit), Tests | ✅ |
| 2 | Daten und Paperless: Spalten per Migration, Einstellungen `CF_PAYMENT_METHOD`, `CF_DUE_DATE`, `PAYMENT_BACKFILL_BATCH`, Auflösen und Anlegen der Felder | ✅ |
| 3 | Sync: Erkennung bei neuen Rechnungen, Vorrang für Paperless, Änderungserkennung, Nachlauf in Portionen | ✅ |
| 4 | Oberfläche und Schnittstelle: Spalten, Filter „Zu überweisen“, Korrektur in der Dokumentansicht und per API, API-Felder und Filter | ✅ (Sichtprüfung bei 1440 und 390 px, hell und dunkel; ein Befund behoben: Auswahlfeld der Korrektur ohne Stil) |
| 5 | Doku und Abschluss: Feature-Doku und Querverweise (5.1) | ✅ Doku; Rollout und Abnahme (5.3) offen |

Hinweise:

- Erkennung, Vorrang, Nachlauf und bekannte Grenzen (kleine Stichprobe, OVH, Stripe) stehen in `feature-documentation/paperless-integration/zahlart.md`.
- Frieda liest die Felder über den bestehenden Agenten-Zugang zu Paperless. Ein eigener Lector-Zugang ist nicht Teil dieses Changes.
- Offen für die Abnahme (Gruppe 5): Stichprobe von 20 Rechnungen, Filter „Zu überweisen“ und Sichtbarkeit der Felder für den Agenten-Benutzer in Paperless. Danach den Change archivieren. Die Gegenprobe mit 25 ungesehenen Bestandsdokumenten ist erledigt (siehe `zahlart.md`).
- Ausgerollt am 2026-12-24 (PR #58). Die Abnahme-Stichprobe zeigte Lücken: automatische Abbuchung bei SaaS-Rechnungen, „Onlinezahlung“, IBAN mit Leerzeichen nach dem Ländercode und weitere Datumsformate.
- Nachbesserung umgesetzt: Regelstand 2 (`DETECTOR_VERSION`) und Neubewertung eigener Werte im Sync (`payment_detector_version`, Entscheidung D10 in `openspec/changes/zahlart-erkennen/design.md`). Ausgerollt am 2026-12-24 (PR #59).
- Befund nach PR #59: Der Nachtrag (`_push_local_payments`) übernahm im selben Lauf Lectors gerade geschriebene Werte als Herkunft `paperless` (veraltete Dokumentliste), die Neubewertung fand deshalb nichts. Behoben in `_push_payment`; einmalige Datenreparatur in `app/db.py` (`_repair_data`, `PRAGMA user_version` 1) setzt `paperless` auf `text` zurück, weil das Feld „Zahlart“ erst an diesem Tag von Lector angelegt wurde und nur Lector Werte gesetzt hatte. Ausgerollt am 2026-12-24 (PR #60).
- **Abnahme 2026-12-24:** Nachlauf über den Bestand abgeschlossen (762 von 773 Rechnungen mit Zahlart), Neubewertung im letzten Lauf ohne Änderung. Stichprobe in Paperless korrekt (u. a. Microsoft 365 und Google Workspace Karte/PayPal, Media Markt bereits bezahlt, Kälte-Klima-Peters Überweisung, Fälligkeiten Starlink/Supabase erkannt). Felder „Zahlart“ und „Fällig am“ ohne eigene Objektrechte, sichtbar wie „Empfänger“. Filter „Zu überweisen“ geprüft (Sortierung nach Fälligkeit). Bereinigung auf Wunsch des Nutzers: 200 Rechnungen mit Fälligkeit vor dem 23.04.2026 (Beginn der N26-Daten) und 19 IT-Rechnungen mit passender N26-Buchung (Abgleich über den simplebanking-Zugang) als überwiesen markiert; danach 33 offene Rechnungen statt 178. Meldung an den Plattform-Agenten entfällt (Entscheidung des Nutzers).
- **Bekannte Grenzen:** Slash-Daten werden als Tag/Monat gelesen; ein in Paperless gesetzter Wert, der genau dem erkannten entspricht, gilt als Lectors Wert; Karten-Abbuchungen in Fremdwährung (z. B. Supabase) passen betraglich nicht zur Rechnung.

## Zusatz-Feature: Agenten-Zugang über Lector-MCP (agenten-mcp-zugang) — im Einsatz seit 2026-12-28, Abnahme mit Paperclip ausstehend

Paperclip-Agenten (zuerst Frieda Fuchs, Finanzen) greifen über den MCP-Endpunkt `/mcp` auf Lector zu: Rechnungen lesen, Zahlart, Fälligkeit und Empfänger pflegen, Rechnungen vormerken und nach sevDesk exportieren. Drei Stufen, Tokens mit Gültigkeit, Seite `/agenten`, Aufrufprotokoll. Schalter `FEATURE_AGENT_MCP` (Standard aus, produktiv an). Change archiviert: `openspec/changes/archive/2026-12-28-agenten-mcp-zugang/`, Spezifikation `openspec/specs/lector-agenten-zugang/`. Doku: `feature-documentation/agenten-zugang/lector-mcp.md`.

| Gruppe | Inhalt | Status |
|---|---|---|
| 1 | Grundlagen: Paket `mcp` gepinnt, Tabellen per Migration, Tokens, Einstellungen | ✅ |
| 2 | Zugangsweg: Ausnahme in der Middleware, Token-Hülle, Rate-Limit | ✅ |
| 3 | Werkzeuge der Stufen 0 bis 2 mit Tests | ✅ |
| 4 | Seite `/agenten`: Anlegen, einmalige Anzeige, Widerruf, letzte Aufrufe | ✅ (Sichtprüfung bei 1440 und 390 px, hell und dunkel; auf Handybreite als Karten) |
| 5 | Doku: Endpunkt, Werkzeugkatalog, Paperclip-Anbindung, Nachzug in den Übersichten | ✅ |
| 6 | Gesamtlauf: ganze Testsuite und ruff (6.1) | ✅ 1800 Tests grün, ruff sauber |
| 7 | Abnahme nach Merge und Rollout | teilweise: Negativproben von außen am 2026-12-28 bestanden (`/mcp` ohne Token 401 mit `WWW-Authenticate: Bearer`, OAuth-Erkennungspfade 404, Rate-Limit 429 ab der 23. schnellen Anfrage, `/invoices` mit fremdem `lec_mcp_`-Token 401). Offen, sobald Paperclip bereit ist: `/invoices` mit echtem Agenten-Token, Verbindung in Paperclip mit Token der Stufe 0 (festhalten, ob Paperclip `Bearer` voranstellt), Stufe-1-Probe für Frieda, Widerruf eines Testzugangs |

Hinweise:

- Voraussetzung `zahlart-erkennen` ist eingesetzt und abgenommen (2026-12-24).
- Rollout 2026-12-28: PR #63 (`ae6a021`), `FEATURE_AGENT_MCP: "true"` in der `docker-compose.yml` des Stacks auf dem NAS. Komodo hat das Image selbst ausgerollt; ein zusätzlicher Deploy von Hand scheiterte an einem Namenskonflikt, ohne Folgen.
- Der Change ist vor der Abnahme archiviert (Entscheidung des Nutzers am 2026-12-28); die offenen Abnahmeschritte stehen nur noch hier.
- Meldung an den Plattform-Agenten: erst, wenn Paperclip bereit ist und der Nutzer es will.
- Betriebshinweise und offene Punkte (Verhalten von Paperclip beim Token-Präfix) stehen in `feature-documentation/agenten-zugang/lector-mcp.md`.

## Fehlerbehebung: OCR-Blockgröße begrenzen (ocr-blockgroesse-begrenzen) — im Einsatz und abgenommen 2026-12-31

Ein gescannter Vertrag (23 Seiten, 2,7 MB) scheiterte zweimal an der Größengrenze von Document AI (41.943.040 Bytes je Anfrage). Ursache war ein zu groß angegebenes Seitenformat, das Lector mit 200 dpi hochgerechnet hat. Change archiviert: `openspec/changes/archive/2026-12-31-ocr-blockgroesse-begrenzen/`, Spezifikation `openspec/specs/ocr-veredelung/`. Doku: `feature-documentation/bildvorverarbeitung.md`, `feature-documentation/ocr-adapter.md`.

| Gruppe | Inhalt | Status |
|---|---|---|
| 1 | Reine Scanseiten werden nicht über ihre Bildauflösung hinaus gerendert (mindestens A4 bei 200 dpi), Renderregel im Fingerabdruck | ✅ |
| 2 | Zu große Blöcke gehen in mehreren Anfragen an die Engine, eine zu große Einzelseite scheitert sofort mit klarer Meldung | ✅ |
| 3 | Gesamtlauf (1825 Tests grün, ruff sauber) und lokale Probe am Vertrag: Blöcke 15,7 und 6,9 MB statt 54,9 und 24,3 MB, Ergebnis-PDF 45 MB statt 158 MB | ✅ |
| 3 | Rollout 2026-12-31: PR #65 (`175c993`), Pull und Deploy von `lector` über Komodo, `/healthz` 200 | ✅ |
| 3 | Abnahme 2026-12-31 mit echtem OCR-Lauf: 23 von 23 Seiten im ersten Versuch in 27 s, in Paperless verknüpft, Volltextsuche findet Wörter aus beiden Blöcken, Seitenbilder in Stichproben gut lesbar | ✅ |

Bewahrte Blöcke aus der Zeit vor dem Update gelten nicht mehr und werden bei einem Wiederholversuch einmalig neu erkannt.
