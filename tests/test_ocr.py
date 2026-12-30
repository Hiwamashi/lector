import json
import random
import time
from types import SimpleNamespace

import pytest
from google.api_core import exceptions as gexc
from PIL import Image
from pypdf import PdfReader

from app.config import Settings
from app.models import OcrPage, OcrToken, ocr_pages_from_payload, ocr_pages_to_payload
from app.ocr import documentai
from app.ocr.base import OcrPermanentError, RateLimiter, chunked
from app.ocr.documentai import DocumentAiAdapter, document_to_pages
from app.pdfbuilder import build_sandwich_pdf


def test_chunked_splits_correctly():
    assert list(chunked(list(range(7)), 3)) == [[0, 1, 2], [3, 4, 5], [6]]
    assert list(chunked([], 3)) == []


def test_rate_limiter_disabled_does_not_sleep():
    rl = RateLimiter(0)
    start = time.monotonic()
    rl.acquire(100)
    assert time.monotonic() - start < 0.05


def test_rate_limiter_throttles():
    # 6000 Seiten/min -> 0.01 s/Seite; 3 Seiten -> >= 0.03 s bis zur nächsten Freigabe
    rl = RateLimiter(6000)
    rl.acquire(3)  # setzt next_allowed
    start = time.monotonic()
    rl.acquire(1)
    assert time.monotonic() - start >= 0.025


def _fake_document():
    """Dupliziert die von Document AI gelieferte Struktur (duck-typed)."""
    token = SimpleNamespace(
        layout=SimpleNamespace(
            text_anchor=SimpleNamespace(
                text_segments=[SimpleNamespace(start_index=0, end_index=5)]
            ),
            bounding_poly=SimpleNamespace(
                normalized_vertices=[
                    SimpleNamespace(x=0.1, y=0.2),
                    SimpleNamespace(x=0.4, y=0.2),
                    SimpleNamespace(x=0.4, y=0.3),
                    SimpleNamespace(x=0.1, y=0.3),
                ]
            ),
            confidence=0.95,
        )
    )
    page = SimpleNamespace(dimension=SimpleNamespace(width=600, height=800), tokens=[token])
    return SimpleNamespace(text="Hallo Welt", pages=[page])


def test_document_to_pages_maps_tokens_and_offset():
    pages = document_to_pages(_fake_document(), page_offset=2)
    assert len(pages) == 1
    page = pages[0]
    assert page.page_index == 2
    assert page.width == 600 and page.height == 800
    assert len(page.tokens) == 1
    tok = page.tokens[0]
    assert tok.text == "Hallo"
    assert (tok.x0, tok.y0, tok.x1, tok.y1) == (0.1, 0.2, 0.4, 0.3)
    assert abs(tok.confidence - 0.95) < 1e-6


# ---------------------------------------------------------------------------
# Serialisierung der Ergebnisstruktur (Zwischenspeicher, openspec design.md D3)
# ---------------------------------------------------------------------------


def _sample_pages():
    return [
        OcrPage(
            page_index=3,
            width=1240.0,
            height=1754.0,
            tokens=[
                OcrToken(text="Rechnung", x0=0.1, y0=0.05, x1=0.3, y1=0.09, confidence=0.98),
                OcrToken(text="1.234,56 €", x0=0.7, y0=0.5, x1=0.9, y1=0.54, confidence=0.71),
            ],
        ),
        OcrPage(page_index=4, width=1240.0, height=1754.0),
    ]


def test_payload_roundtrip_preserves_every_field():
    original = _sample_pages()

    restored = ocr_pages_from_payload(json.loads(json.dumps(ocr_pages_to_payload(original))))

    assert restored == original
    first = restored[0].tokens[1]
    assert first.text == "1.234,56 €"
    assert (first.x0, first.y0, first.x1, first.y1) == (0.7, 0.5, 0.9, 0.54)
    assert first.confidence == 0.71
    assert restored[1].tokens == []


@pytest.mark.parametrize(
    "broken",
    [
        [{"width": 1.0, "height": 2.0, "tokens": []}],  # page_index fehlt
        [{"page_index": 0, "height": 2.0, "tokens": []}],  # width fehlt
        [{"page_index": "null", "width": 1.0, "height": 2.0, "tokens": []}],  # falscher Typ
        [{"page_index": 0, "width": "breit", "height": 2.0, "tokens": []}],  # falscher Typ
        [{"page_index": 0, "width": 1.0, "height": 2.0, "tokens": {}}],  # tokens keine Liste
        [{"page_index": 0, "width": 1.0, "height": 2.0, "tokens": [{"x0": 0.1}]}],  # text fehlt
        [{"page_index": 0, "width": 1.0, "height": 2.0, "tokens": [{"text": 5, "x0": 0.1}]}],
        [
            {  # Koordinate fehlt
                "page_index": 0,
                "width": 1.0,
                "height": 2.0,
                "tokens": [{"text": "a", "x0": 0.1, "y0": 0.1, "x1": 0.2, "confidence": 1.0}],
            }
        ],
        "keine Liste",
        {},
        [None],
        None,
    ],
)
def test_payload_rejects_broken_data(broken):
    with pytest.raises(ValueError):
        ocr_pages_from_payload(broken)


class _FailingClient:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def process_document(self, request):
        raise self._error


def _adapter_with(error: Exception) -> DocumentAiAdapter:
    adapter = DocumentAiAdapter(Settings(_env_file=None))
    adapter._client = _FailingClient(error)
    adapter._processor_name = "projects/p/locations/eu/processors/x"
    return adapter


def test_invalid_argument_becomes_permanent_error():
    adapter = _adapter_with(gexc.InvalidArgument("Dokument nicht lesbar"))
    with pytest.raises(OcrPermanentError, match="Wiederholen hilft nicht"):
        adapter._process_chunk([Image.new("RGB", (10, 10))])


@pytest.mark.parametrize(
    "error",
    [
        gexc.ServiceUnavailable("weg"),
        gexc.DeadlineExceeded("zu langsam"),
        gexc.ResourceExhausted("Kontingent"),
        gexc.InternalServerError("kaputt"),
        gexc.PermissionDenied("Konfiguration"),
    ],
)
def test_other_errors_stay_retryable(error):
    adapter = _adapter_with(error)
    with pytest.raises(type(error)) as caught:
        adapter._process_chunk([Image.new("RGB", (10, 10))])
    assert not isinstance(caught.value, OcrPermanentError)


# ---------------------------------------------------------------------------
# Größengrenze je Anfrage (openspec ocr-blockgroesse-begrenzen, design.md D2/D3)
# ---------------------------------------------------------------------------


def _noise_page(number: int) -> Image.Image:
    """Kaum komprimierbare Seite (gut 10.000 Bytes als TIFF); die Breite nennt die Seite."""
    width = 100 + number
    return Image.frombytes("L", (width, 100), random.Random(number).randbytes(width * 100))


class _RecordingEngine:
    """Ersetzt `_process_chunk`: merkt sich je Anfrage die Seiten und die kodierte Größe.

    Jede Antwortseite trägt als Text die Nummer des gesendeten Seitenbilds, damit sich die
    Zuordnung Seite → Text prüfen lässt. `short_at` = Anfrage, deren Antwort eine Seite zu
    wenig enthält; `extra_at` = Anfrage mit einer Seite zu viel.
    """

    def __init__(self, *, short_at=None, extra_at=None) -> None:
        self.requests: list[list[int]] = []
        self.sizes: list[int] = []
        self._short_at, self._extra_at = short_at, extra_at

    def __call__(self, pages):
        index = len(self.requests)
        numbers = [page.width - 100 for page in pages]
        self.requests.append(numbers)
        self.sizes.append(len(documentai._pages_to_tiff(pages)))
        if index == self._short_at:
            numbers = numbers[:-1]
        if index == self._extra_at:
            numbers = [*numbers, 99]
        text = "".join(f"S{n:02d}" for n in numbers)
        return SimpleNamespace(
            text=text,
            pages=[_page_with_token(position * 3) for position in range(len(numbers))],
        )


def _page_with_token(start: int):
    layout = SimpleNamespace(
        text_anchor=SimpleNamespace(
            text_segments=[SimpleNamespace(start_index=start, end_index=start + 3)]
        ),
        bounding_poly=SimpleNamespace(
            normalized_vertices=[SimpleNamespace(x=0.1, y=0.1), SimpleNamespace(x=0.6, y=0.2)]
        ),
        confidence=0.9,
    )
    return SimpleNamespace(
        dimension=SimpleNamespace(width=100.0, height=100.0),
        tokens=[SimpleNamespace(layout=layout)],
    )


def _split_adapter(engine) -> DocumentAiAdapter:
    adapter = DocumentAiAdapter(Settings(_env_file=None, DOCAI_MAX_PAGES_PER_MINUTE="0"))
    adapter._process_chunk = engine
    return adapter


def _texts(result):
    return [(p.page_index, [t.text for t in p.tokens]) for p in result.pages]


def test_block_over_size_limit_goes_out_in_several_requests(monkeypatch):
    monkeypatch.setattr(documentai, "DOCAI_MAX_REQUEST_BYTES", 25_000)
    engine = _RecordingEngine()

    _split_adapter(engine).process([_noise_page(n) for n in range(15)])

    assert len(engine.requests) > 1
    assert all(size <= 25_000 for size in engine.sizes)
    assert [n for request in engine.requests for n in request] == list(range(15))


def test_split_block_keeps_text_on_its_page(monkeypatch, tmp_path):
    """Auch im zweiten Block (Seiten 16–20) bleibt `page_index` lückenlos und in Reihenfolge."""
    monkeypatch.setattr(documentai, "DOCAI_MAX_REQUEST_BYTES", 25_000)
    images = [_noise_page(n) for n in range(20)]
    engine = _RecordingEngine()

    result = _split_adapter(engine).process(images)

    assert _texts(result) == [(n, [f"S{n:02d}"]) for n in range(20)]
    out = build_sandwich_pdf(images, result, tmp_path / "out.pdf")
    assert [p.extract_text().strip() for p in PdfReader(str(out)).pages] == [
        f"S{n:02d}" for n in range(20)
    ]


def test_block_under_size_limit_is_one_request_without_extra_encoding(monkeypatch):
    calls: list[int] = []
    encode = documentai._pages_to_tiff

    def counting(pages):
        calls.append(len(pages))
        return encode(pages)

    monkeypatch.setattr(documentai, "_pages_to_tiff", counting)
    adapter = _split_adapter(lambda pages: SimpleNamespace(text="", pages=[]))

    adapter.process([_noise_page(n) for n in range(3)])

    assert calls == []


def test_quick_check_counts_three_bytes_per_rgb_pixel(monkeypatch):
    """Unkodiert 30.000 Bytes je RGB-Seite: Ohne den Bildmodus bliebe der Block ungeteilt."""
    monkeypatch.setattr(documentai, "DOCAI_MAX_REQUEST_BYTES", 40_000)
    pages = [
        Image.frombytes("RGB", (100, 100), random.Random(n).randbytes(30_000)) for n in range(2)
    ]

    assert [len(part) for part in documentai._split_by_size(pages, 0)] == [1, 1]


@pytest.mark.parametrize("short_at", [0, 1])
def test_short_answer_for_a_part_does_not_shift_other_pages(monkeypatch, short_at):
    monkeypatch.setattr(documentai, "DOCAI_MAX_REQUEST_BYTES", 25_000)
    engine = _RecordingEngine(short_at=short_at)

    result = _split_adapter(engine).process([_noise_page(n) for n in range(6)])

    missing = engine.requests[short_at][-1]
    assert _texts(result) == [(n, [f"S{n:02d}"]) for n in range(6) if n != missing]


def test_surplus_page_in_a_part_is_dropped(monkeypatch):
    monkeypatch.setattr(documentai, "DOCAI_MAX_REQUEST_BYTES", 25_000)

    result = _split_adapter(_RecordingEngine(extra_at=0)).process(
        [_noise_page(n) for n in range(4)]
    )

    assert _texts(result) == [(n, [f"S{n:02d}"]) for n in range(4)]


@pytest.mark.parametrize("big_index", [3, 17])
def test_single_page_over_limit_fails_before_any_request_of_its_block(monkeypatch, big_index):
    """`big_index` 17 liegt im zweiten Block: Der erste ist dann schon erkannt."""
    monkeypatch.setattr(documentai, "DOCAI_MAX_REQUEST_BYTES", 25_000)
    images = [_noise_page(n) for n in range(20)]
    images[big_index] = Image.frombytes("L", (300, 300), random.Random(0).randbytes(90_000))
    size = len(documentai._pages_to_tiff([images[big_index]]))
    engine = _RecordingEngine()

    with pytest.raises(OcrPermanentError) as caught:
        _split_adapter(engine).process(images)

    message = str(caught.value)
    assert f"Seite {big_index + 1} " in message
    assert f"{size:,}".replace(",", ".") in message
    assert "25.000" in message
    sent = [n for request in engine.requests for n in request]
    assert sent == list(range(15 if big_index >= 15 else 0))


def test_request_limit_stays_below_the_engine_limit():
    assert documentai.DOCAI_MAX_REQUEST_BYTES == 40_000_000 < 41_943_040
