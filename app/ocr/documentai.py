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


def _pages_to_tiff(pages: list[Image.Image]) -> bytes:
    buf = io.BytesIO()
    first, rest = pages[0], pages[1:]
    first.save(buf, format="TIFF", save_all=True, append_images=rest, compression="tiff_deflate")
    return buf.getvalue()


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
                self._rate_limiter.acquire(len(chunk))
                document = self._process_chunk(chunk)
                chunk_pages = document_to_pages(document, offset)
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
