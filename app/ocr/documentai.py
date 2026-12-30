"""Google Document AI Adapter (Enterprise Document OCR, Region `eu`).

Sendet Seitenblöcke (≤ Seitenlimit) als mehrseitiges TIFF an die Online-Process-API und
wandelt die Antwort in das engine-unabhängige `OcrResult` mit normalisierten Bounding-Boxes.
"""

from __future__ import annotations

import io

from google.api_core.exceptions import InvalidArgument
from PIL import Image

from ..config import Settings
from ..models import OcrPage, OcrResult, OcrToken
from .base import (
    ChunkStore,
    OcrAdapter,
    OcrPermanentError,
    ProgressCallback,
    RateLimiter,
    chunked,
)

# Online-Process-Limit der Document-AI-Engine (siehe PRD: ≤ 15 Seiten pro Block).
DOCAI_ONLINE_PAGE_LIMIT = 15

# Größengrenze je Anfrage. Die Engine nimmt höchstens 41.943.040 Bytes je Dokument; der
# Abstand deckt den TIFF-Overhead ab.
DOCAI_MAX_REQUEST_BYTES = 40_000_000

# Unkomprimierte Bytes je Pixel für die Schnellprüfung; jeder andere Modus zählt als 4.
_BYTES_PER_PIXEL = {"L": 1, "RGB": 3}


def _pages_to_tiff(pages: list[Image.Image]) -> bytes:
    buf = io.BytesIO()
    first, rest = pages[0], pages[1:]
    first.save(buf, format="TIFF", save_all=True, append_images=rest, compression="tiff_deflate")
    return buf.getvalue()


def _raw_size(page: Image.Image) -> int:
    return page.width * page.height * _BYTES_PER_PIXEL.get(page.mode, 4)


def _format_bytes(size: int) -> str:
    return f"{size:,}".replace(",", ".") + " Bytes"


def _split_by_size(pages: list[Image.Image], page_offset: int) -> list[list[Image.Image]]:
    """Verteilt einen Block auf Anfragen, die die Größengrenze einhalten.

    Die Teile enthalten aufeinanderfolgende Seiten in der ursprünglichen Reihenfolge.
    `page_offset` = Index der ersten Blockseite im Dokument, für die Fehlermeldung.
    """
    limit = DOCAI_MAX_REQUEST_BYTES
    # Schnellprüfung: Passt der Block schon unkomprimiert, entfällt das Kodieren zum Messen.
    if sum(_raw_size(page) for page in pages) <= limit:
        return [pages]

    parts: list[list[Image.Image]] = []
    part_size = 0
    for number, page in enumerate(pages, start=page_offset + 1):
        size = len(_pages_to_tiff([page]))
        if size > limit:
            raise OcrPermanentError(
                f"Seite {number} ist mit {_format_bytes(size)} zu groß für die "
                f"Texterkennung, je Anfrage sind höchstens {_format_bytes(limit)} möglich."
            )
        if not parts or part_size + size > limit:
            parts.append([])
            part_size = 0
        parts[-1].append(page)
        part_size += size
    return parts


def _text_from_anchor(anchor, full_text: str) -> str:
    if anchor is None or not getattr(anchor, "text_segments", None):
        return ""
    parts: list[str] = []
    for seg in anchor.text_segments:
        start = int(getattr(seg, "start_index", 0) or 0)
        end = int(getattr(seg, "end_index", 0) or 0)
        parts.append(full_text[start:end])
    return "".join(parts)


def _box_from_vertices(vertices) -> tuple[float, float, float, float]:
    xs = [float(v.x) for v in vertices]
    ys = [float(v.y) for v in vertices]
    return min(xs), min(ys), max(xs), max(ys)


def document_to_pages(document, page_offset: int) -> list[OcrPage]:
    """Wandelt ein Document-AI-`Document` in OcrPages. `page_offset` = globaler Index des
    ersten Blocks. Reine Funktion (duck-typed), damit sie ohne echte API testbar bleibt."""
    full_text = getattr(document, "text", "") or ""
    result: list[OcrPage] = []
    for local_idx, page in enumerate(document.pages):
        dim = page.dimension
        ocr_page = OcrPage(
            page_index=page_offset + local_idx,
            width=float(dim.width),
            height=float(dim.height),
        )
        for token in getattr(page, "tokens", []):
            layout = token.layout
            text = _text_from_anchor(layout.text_anchor, full_text)
            vertices = layout.bounding_poly.normalized_vertices
            if not vertices:
                continue
            x0, y0, x1, y1 = _box_from_vertices(vertices)
            ocr_page.tokens.append(
                OcrToken(
                    text=text,
                    x0=x0,
                    y0=y0,
                    x1=x1,
                    y1=y1,
                    confidence=float(getattr(layout, "confidence", 1.0) or 1.0),
                )
            )
        result.append(ocr_page)
    return result


class DocumentAiAdapter(OcrAdapter):
    name = "documentai"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._rate_limiter = RateLimiter(settings.docai_max_pages_per_minute)
        self._client = None
        self._processor_name: str | None = None

    @property
    def page_limit(self) -> int:
        configured = self._settings.chunk_size_pages
        if configured > 0:
            return min(configured, DOCAI_ONLINE_PAGE_LIMIT)
        return DOCAI_ONLINE_PAGE_LIMIT

    @property
    def identity(self) -> str:
        """Projekt, Region und Prozessor — erst damit ist die Engine eindeutig.

        Derselbe Prozessorname existiert potenziell in mehreren Projekten/Regionen; der
        Pfad `projects/{project}/locations/{loc}/processors/{id}` (wie ihn `_ensure_client`
        für den echten Aufruf baut) ist die kleinste eindeutige Angabe. Absichtlich ohne
        Erzeugung des Clients — die Kennung muss auch ohne Credentials berechenbar sein.
        """
        return (
            f"projects/{self._settings.gcp_project_id}"
            f"/locations/{self._settings.docai_location}"
            f"/processors/{self._settings.docai_processor_id}"
        )

    def _ensure_client(self):
        if self._client is not None:
            return
        from google.api_core.client_options import ClientOptions
        from google.cloud import documentai

        location = self._settings.docai_location
        opts = ClientOptions(api_endpoint=f"{location}-documentai.googleapis.com")
        self._client = documentai.DocumentProcessorServiceClient(client_options=opts)
        self._processor_name = self._client.processor_path(
            self._settings.gcp_project_id, location, self._settings.docai_processor_id
        )

    def _process_chunk(self, pages: list[Image.Image]):
        from google.cloud import documentai

        self._ensure_client()
        raw = documentai.RawDocument(content=_pages_to_tiff(pages), mime_type="image/tiff")
        request = documentai.ProcessRequest(name=self._processor_name, raw_document=raw)
        try:
            response = self._client.process_document(request=request)
        except InvalidArgument as exc:
            # HTTP 400: Die Engine lehnt genau diesen Inhalt ab. Alle anderen Fehler
            # (Zeitüberschreitung, Kontingent, Serverfehler, Berechtigung) bleiben wiederholbar.
            raise OcrPermanentError(
                f"Document AI lehnt das Dokument als ungültige Eingabe ab, ein Wiederholen "
                f"hilft nicht: {exc}"
            ) from exc
        return response.document

    def _recognize(self, parts: list[list[Image.Image]], page_offset: int) -> list[OcrPage]:
        """Schickt die Teile eines Blocks nacheinander an die Engine und führt sie zusammen.

        Der Seitenversatz folgt den gesendeten Seiten, nicht den beantworteten: Eine
        verkürzte Antwort verschiebt so die übrigen Seiten nicht, und der Block bleibt zu
        kurz, um später aus dem Zwischenspeicher verwendet zu werden. Überzählige Seiten
        werden verworfen, damit sie keine fehlenden aufwiegen.
        """
        result: list[OcrPage] = []
        for part in parts:
            document = self._process_chunk(part)
            result.extend(document_to_pages(document, page_offset)[: len(part)])
            page_offset += len(part)
        return result

    def process(
        self,
        pages: list[Image.Image],
        progress: ProgressCallback | None = None,
        store: ChunkStore | None = None,
    ) -> OcrResult:
        result = OcrResult()
        processed = 0
        offset = 0
        for chunk_index, chunk in enumerate(chunked(pages, self.page_limit)):
            cached = store.get(chunk_index) if store else None
            # Ein bewahrter Block gilt nur, wenn seine Seitenzahl zur tatsächlichen
            # Blocklänge passt — eine leere oder verkürzte Antwort (HTTP 200, aber ohne
            # Inhalt) darf den fehlenden Textlayer nicht dauerhaft festschreiben.
            from_cache = cached is not None and len(cached) == len(chunk)
            if from_cache:
                result.pages.extend(cached)
            else:
                # Die Drosselung sitzt bewusst HINTER dem Nachsehen: Sie schützt die Quota
                # der Engine, und ohne Anfrage gibt es nichts zu drosseln. Andernfalls wäre
                # ein Wiederholversuch, der jede Seite aus dem Zwischenspeicher bedient,
                # genauso langsam wie der ursprüngliche Lauf.
                # Vor der ersten Anfrage aufteilen: Eine zu große Einzelseite kostet so nichts.
                parts = _split_by_size(chunk, offset)
                self._rate_limiter.acquire(len(chunk))
                chunk_pages = self._recognize(parts, offset)
                result.pages.extend(chunk_pages)
                # Ablegen, bevor der nächste Block beginnt — scheitert der, ist dieser
                # bereits in Sicherheit.
                if store:
                    store.put(chunk_index, chunk_pages)
            offset += len(chunk)
            processed += len(chunk)
            if progress:
                progress(processed, from_cache)
        return result
