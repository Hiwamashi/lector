# OCR-Adapter-Interface & Document AI

**Paket:** `app/ocr/` — `base.py` (Interface), `documentai.py` (Engine), `__init__.py` (Factory)

## Interface (`OcrAdapter`)

Engine-unabhängig (PRD §4.4). Vertrag:

- `page_limit: int` — maximale Seitenzahl pro Online-Request der Engine.
- `identity: str` — alles, was diese Engine für ein Erkennungsergebnis identifiziert.
  Vorgabewert ist `name`; eine Engine mit mehreren Konfigurationen (Projekt, Region,
  Prozessor, Modellversion, …) **muss** die Eigenschaft überschreiben, sonst bliebe ein
  bewahrter Block nach dem Umkonfigurieren fälschlich gültig (siehe unten,
  Document-AI-Adapter).
- `process(pages, progress, store) -> OcrResult` — erkennt Text + Bounding-Boxes für alle
  Seiten, **chunkt intern** bis `page_limit` und meldet über
  `progress(processed_pages, from_cache)` den kumulierten Fortschritt. `store` ist optional
  (siehe unten); `from_cache` hat einen Vorgabewert, ein Aufruf mit nur der Seitenzahl trägt
  also weiterhin.

`OcrResult` enthält pro Seite (`OcrPage`) eine Liste `OcrToken` mit Text und **normalisierten**
Box-Koordinaten (0..1, Ursprung oben-links) — engine-unabhängig.

Hilfen in `base.py`: `chunked(items, size)`, `RateLimiter` (seitenbasiertes Throttling) und
`SafeChunkStore` (Fehlerhülle um den Zwischenspeicher).

### Was eine neue Engine erbt: der Zwischenspeicher

Ist `store` gesetzt, **muss** der Adapter vor jedem Block dort nachsehen
(`store.get(chunk_index)`) und einen Treffer verwenden, statt die Engine zu fragen; jeden
frisch erkannten Block legt er ab (`store.put(chunk_index, pages)`), **bevor** der nächste
beginnt. Damit kostet ein Wiederholversuch nur noch die fehlenden Blöcke.

Der Adapter kennt dabei nur **Blockindizes**. An welchen Vorgang und welche Bedingungen ein
Eintrag gebunden ist, entscheidet der Aufrufer, der den Ablageort fertig bestückt übergibt
(`_RepositoryChunkStore` in `app/pipeline.py`). Die Fehlerhülle (`SafeChunkStore`) legt
ebenfalls der Aufrufer um den Store, **bevor** er ihn übergibt — der Adapter verlässt sich
darauf und bleibt selbst nicht defensiv. Eine neue Engine erbt die Ersparnis also, ohne etwas
über Prüfsummen, Einstellungen oder Fehlertoleranz wissen zu müssen — sie muss nur die zwei
Regeln oben einhalten.

Zwei Fallstricke, an denen der Document-AI-Adapter sich orientiert:

- **Die Drosselung gehört hinter das Nachsehen.** Sie schützt die Quota; ohne Anfrage gibt es
  nichts zu drosseln. Davor stehend würde sie einen Lauf aus dem Zwischenspeicher genauso
  langsam machen wie den ursprünglichen.
- **`progress` bekommt mitgeteilt, woher der Block kam.** Sonst sieht ein Lauf, der ein
  langes Dokument in Sekunden abschließt, wie eine Fehlfunktion aus.

Einzelheiten: [chunk-teilergebnisse.md](chunk-teilergebnisse.md).

`get_adapter(settings)` wählt anhand `OCR_PROVIDER` die Implementierung — Einstiegspunkt für
spätere Engines (Cloud Vision, AWS Textract).

## Document-AI-Adapter

- Region-Endpoint `<DOCAI_LOCATION>-documentai.googleapis.com`; Client wird **lazy** beim
  ersten Aufruf erzeugt (Start ohne Credentials möglich).
- `page_limit` = `min(CHUNK_SIZE_PAGES, 15)` (Online-Limit der Engine).
- `identity` = `projects/{GCP_PROJECT_ID}/locations/{DOCAI_LOCATION}/processors/{DOCAI_PROCESSOR_ID}`
  — derselbe Pfad, den `_ensure_client` für den echten Aufruf baut. Erst diese Kombination
  identifiziert einen Prozessor eindeutig; nur der Name allein tut es nicht. Wird ohne
  Client-Erzeugung berechnet, damit die Kennung auch ohne Credentials verfügbar ist.
- Pro Anfrage: Seiten → mehrseitiges TIFF (in-memory) → `process_document`. Antwort wird über die
  **reine** Funktion `document_to_pages(document, page_offset)` in `OcrPage`/`OcrToken`
  übersetzt (duck-typed, daher ohne echte API testbar). Ein Block ist in der Regel eine
  Anfrage.
- **Größengrenze je Anfrage:** Die Engine nimmt höchstens 41.943.040 Bytes je Dokument;
  Lector hält `DOCAI_MAX_REQUEST_BYTES` = 40.000.000 ein (Konstante, keine Einstellung). Vor
  der ersten Anfrage eines Blocks teilt `_split_by_size` ihn auf:
  - Schnellprüfung: Liegen die unkomprimierten Bilddaten zusammen innerhalb der Grenze (L
    1 Byte, RGB 3 Byte, andere Modi 4 Byte je Pixel), bleibt der Block ungeteilt und wird
    nicht zusätzlich kodiert.
  - Sonst wird jede Seite einzeln kodiert und gemessen; aufeinanderfolgende Seiten werden
    zu Anfragen zusammengefasst, solange die Summe die Grenze nicht überschreitet.
- **Aufgeteilter Block:** Er bleibt nach außen **ein** Block — eine Drosselung, ein Eintrag
  im Zwischenspeicher (erst nach allen Anfragen), eine Fortschrittsmeldung. Scheitert eine
  spätere Anfrage, werden auch die früheren beim Wiederholen erneut gesendet. Der
  Seitenversatz folgt den gesendeten Seiten: Antwortet die Engine zu einem Teil verkürzt,
  verschiebt sich nichts, und der zu kurze Block gilt nicht als Treffer. Überzählige Seiten
  einer Antwort werden verworfen.
- **Einzelne Seite über der Grenze:** `OcrPermanentError` mit Seitennummer im Dokument,
  Größe und Grenze — ohne Anfrage für diesen Block; die Pipeline setzt den Vorgang sofort
  auf `failed`. Frühere Blöcke sind dann bereits erkannt.
- **Fehlerunterscheidung:** `InvalidArgument` (HTTP 400) wird in `OcrPermanentError`
  (`app/ocr/base.py`) übersetzt; die Pipeline wiederholt dann nicht (siehe
  [pipeline-lifecycle-retry.md](pipeline-lifecycle-retry.md)). Alle anderen Fehler werden
  unverändert weitergereicht und bleiben wiederholbar.
- **Throttling:** `RateLimiter(DOCAI_MAX_PAGES_PER_MINUTE)` hält die Durchschnittsrate ein
  (PRD offene Frage 3) — angewandt nur auf Blöcke, die tatsächlich an die Engine gehen.
- **Zwischenspeicher:** vor jedem Block wird nachgesehen, jeder frisch erkannte Block wird
  abgelegt. Siehe [chunk-teilergebnisse.md](chunk-teilergebnisse.md).
