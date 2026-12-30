"""Seitenzählung ohne Rasterung (siehe openspec design.md D1)."""

import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.models import DocType, OcrPage, OcrResult, OcrToken
from app.pages import count_pages, extract_pages
from app.pdfbuilder import build_sandwich_pdf


def _make_pdf(path, pages=2):
    c = canvas.Canvas(str(path))
    for i in range(pages):
        c.drawString(100, 700, f"Seite {i + 1}")
        c.showPage()
    c.save()


def _make_tiff(path, frames=3):
    imgs = [Image.new("RGB", (60, 80), (i * 40, 120, 200)) for i in range(frames)]
    imgs[0].save(str(path), save_all=True, append_images=imgs[1:])


def _make_png(path):
    Image.new("RGB", (40, 50), (10, 20, 30)).save(str(path))


@pytest.mark.parametrize("pages", [1, 2, 7])
def test_count_pages_pdf(tmp_path, pages):
    src = tmp_path / "scan.pdf"
    _make_pdf(src, pages=pages)

    assert count_pages(src, DocType.PDF) == pages


@pytest.mark.parametrize("frames", [1, 3])
def test_count_pages_tiff(tmp_path, frames):
    src = tmp_path / "scan.tiff"
    _make_tiff(src, frames=frames)

    assert count_pages(src, DocType.TIFF) == frames


def test_count_pages_single_image(tmp_path):
    src = tmp_path / "foto.png"
    _make_png(src)

    assert count_pages(src, DocType.IMAGE) == 1


def test_count_pages_rejects_unsupported_type(tmp_path):
    src = tmp_path / "rechnung.xml"
    src.write_text("<Invoice/>", encoding="utf-8")

    with pytest.raises(ValueError):
        count_pages(src, DocType.ERECHNUNG_XML)


def test_count_matches_extraction_for_pdf(tmp_path):
    """D1: eine Abweichung würde nach einer Zahl blockieren, die später nicht gilt."""
    src = tmp_path / "scan.pdf"
    _make_pdf(src, pages=5)

    assert count_pages(src, DocType.PDF) == len(extract_pages(src, DocType.PDF))


def test_count_matches_extraction_for_tiff(tmp_path):
    src = tmp_path / "scan.tiff"
    _make_tiff(src, frames=4)

    assert count_pages(src, DocType.TIFF) == len(extract_pages(src, DocType.TIFF))


def test_count_matches_extraction_for_image(tmp_path):
    src = tmp_path / "foto.png"
    _make_png(src)

    assert count_pages(src, DocType.IMAGE) == len(extract_pages(src, DocType.IMAGE))


def test_counting_does_not_rasterize(tmp_path, monkeypatch):
    """Die Zählung darf keine Seite rendern — sonst verschiebt die Grenze den Schaden
    nur von Geld auf Arbeitsspeicher."""
    src = tmp_path / "scan.pdf"
    _make_pdf(src, pages=3)

    def explode(*args, **kwargs):
        raise AssertionError("render() darf beim Zählen nicht aufgerufen werden")

    monkeypatch.setattr(pdfium.PdfPage, "render", explode)

    assert count_pages(src, DocType.PDF) == 3

    # Gegenprobe: derselbe Patch bringt die Extraktion zu Fall — er greift also.
    with pytest.raises(AssertionError):
        extract_pages(src, DocType.PDF)


# --- Renderauflösung je Seite (openspec ocr-blockgroesse-begrenzen, D1) ---------------

SCAN_PX = (1239, 1752)
A2_PT = (1191, 1684)
A4_PT = (595, 842)


def _image(size):
    return ImageReader(Image.new("RGB", size, (200, 200, 200)))


def _page_pdf(path, page_size, draw):
    c = canvas.Canvas(str(path), pagesize=page_size)
    draw(c)
    c.showPage()
    c.save()
    return path


def _full_page_scan(c, size=SCAN_PX, image_px=SCAN_PX):
    c.drawImage(_image(image_px), 0, 0, width=size[0], height=size[1])


def _assert_long_edge(path, expected):
    (image,) = extract_pages(path, DocType.PDF)
    assert abs(max(image.size) - expected) <= 1, image.size


def test_scan_with_oversized_page_format_is_capped(tmp_path):
    src = _page_pdf(tmp_path / "scan.pdf", SCAN_PX, _full_page_scan)

    _assert_long_edge(src, 2339)


def test_scan_with_invisible_text_layer_counts_as_scan(tmp_path):
    """Lectors eigene Ergebnisse sind genau so aufgebaut."""
    src = tmp_path / "ergebnis.pdf"
    page = OcrPage(0, *SCAN_PX, tokens=[OcrToken("Mietvertrag", 0.1, 0.1, 0.4, 0.15)])
    build_sandwich_pdf([Image.new("RGB", SCAN_PX, (200, 200, 200))], OcrResult([page]), src)

    _assert_long_edge(src, 2339)


def test_page_with_visible_text_keeps_200_dpi(tmp_path):
    def draw(c):
        _full_page_scan(c)
        c.drawString(100, 700, "sichtbar")

    _assert_long_edge(_page_pdf(tmp_path / "text.pdf", SCAN_PX, draw), 4867)


def test_page_with_vector_content_keeps_200_dpi(tmp_path):
    def draw(c):
        _full_page_scan(c)
        c.line(100, 100, 500, 500)

    _assert_long_edge(_page_pdf(tmp_path / "linie.pdf", SCAN_PX, draw), 4867)


def test_page_without_image_keeps_200_dpi(tmp_path):
    src = _page_pdf(tmp_path / "leer.pdf", SCAN_PX, lambda c: None)

    _assert_long_edge(src, 4867)


def test_true_large_format_scan_keeps_200_dpi(tmp_path):
    """A2 mit 200-dpi-Bild: die Auflösung ist echt und bleibt erhalten."""

    def draw(c):
        _full_page_scan(c, size=A2_PT, image_px=(3309, 4678))

    _assert_long_edge(_page_pdf(tmp_path / "a2.pdf", A2_PT, draw), 4678)


def test_a4_page_keeps_200_dpi_regardless_of_image_resolution(tmp_path):
    def draw(c):
        _full_page_scan(c, size=A4_PT, image_px=A4_PT)  # 72 dpi

    _assert_long_edge(_page_pdf(tmp_path / "a4.pdf", A4_PT, draw), 2339)


def test_highest_image_resolution_on_the_page_counts(tmp_path):
    def draw(c):
        _full_page_scan(c)  # 72 dpi
        c.drawImage(_image((300, 300)), 100, 100, width=150, height=150)  # 144 dpi

    _assert_long_edge(_page_pdf(tmp_path / "zwei.pdf", SCAN_PX, draw), 2 * 1752)


def test_image_rotated_by_90_degrees(tmp_path):
    width, height = SCAN_PX

    def draw(c):
        c.translate(width, 0)
        c.rotate(90)
        c.drawImage(_image((height, width)), 0, 0, width=height, height=width)

    _assert_long_edge(_page_pdf(tmp_path / "gedreht.pdf", SCAN_PX, draw), 2339)


def test_image_inside_a_form_keeps_200_dpi(tmp_path):
    """Formulare können eigene Transformationen tragen — dort wird nicht gerechnet."""

    def draw(c):
        c.beginForm("huelle")
        _full_page_scan(c)
        c.endForm()
        c.doForm("huelle")

    _assert_long_edge(_page_pdf(tmp_path / "form.pdf", SCAN_PX, draw), 4867)


def test_scan_with_annotation_keeps_200_dpi(tmp_path):
    """Anmerkungen werden mitgerendert, sind aber keine Seitenobjekte."""

    def draw(c):
        _full_page_scan(c)
        c.freeTextAnnotation("Stempel", "/Helv 24 Tf 0 g", Rect=(100, 100, 400, 200))

    _assert_long_edge(_page_pdf(tmp_path / "anmerkung.pdf", SCAN_PX, draw), 4867)


def test_slightly_skewed_large_format_scan_keeps_200_dpi(tmp_path):
    """Die Box eines schräg platzierten Bildes ist größer als das Bild selbst."""

    def draw(c):
        c.rotate(2)
        _full_page_scan(c, size=A2_PT, image_px=(3309, 4678))

    _assert_long_edge(_page_pdf(tmp_path / "schraeg.pdf", A2_PT, draw), 4678)
