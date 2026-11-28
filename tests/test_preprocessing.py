import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.config import Settings
from app.preprocessing import enhance_contrast, preprocess_page


def _text_page(width=600, height=800) -> Image.Image:
    """Erzeugt eine weiße Seite mit mehreren horizontalen schwarzen 'Textzeilen'."""
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    for y in range(80, height - 80, 60):
        draw.rectangle([60, y, width - 60, y + 18], fill="black")
    return img


def test_enhance_contrast_returns_grayscale():
    page = _text_page()
    out = enhance_contrast(page)
    assert out.mode == "L"


def _colored_page() -> Image.Image:
    page = _text_page()
    ImageDraw.Draw(page).rectangle([400, 20, 560, 70], fill=(220, 30, 30))
    return page


def test_preprocess_page_respects_flags():
    page = _text_page()
    settings = Settings(PREPROCESS_CONTRAST="false")
    out = preprocess_page(page, settings)
    # Ohne aktive Schritte bleiben beide Bilder unverändert (gleiche Größe, RGB)
    for img in (out.visible, out.ocr):
        assert img.size == page.size
        assert img.mode == "RGB"
        assert np.array_equal(np.array(img), np.array(page))


def test_contrast_only_affects_the_ocr_image():
    page = _colored_page()
    settings = Settings(PREPROCESS_CONTRAST="true")
    out = preprocess_page(page, settings)
    assert out.ocr.mode == "L"
    assert out.visible.mode == "RGB"
    assert out.visible.getpixel((480, 45)) == (220, 30, 30)


def test_visible_layer_ignores_the_contrast_switch():
    page = _colored_page()
    an = preprocess_page(page, Settings(PREPROCESS_CONTRAST="true"))
    aus = preprocess_page(page, Settings(PREPROCESS_CONTRAST="false"))
    assert np.array_equal(np.array(an.visible), np.array(aus.visible))


def _email_layout_page(width=600, height=800) -> Image.Image:
    """Seite im E-Mail-Layout (Paperless #1613): Kopfzeilen oben links, Logo mittig,
    Textblock und eingerückte Kurzzeilen. Ein minAreaRect über alle Textpixel meldete hier
    rund 20°."""
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    for y in range(40, 130, 22):
        draw.rectangle([40, y, 260, y + 10], fill="black")
    draw.rectangle([240, 150, 360, 210], fill=(30, 60, 160))
    for y in range(260, 560, 24):
        draw.rectangle([40, y, width - 40, y + 10], fill="black")
    for y in range(580, 700, 24):
        draw.rectangle([120, y, 300, y + 10], fill="black")
    return img


@pytest.mark.parametrize("contrast", ["true", "false"])
def test_skewed_page_is_not_rotated(contrast):
    skewed = _colored_page().rotate(-7, expand=False, fillcolor="white")
    out = preprocess_page(skewed, Settings(PREPROCESS_CONTRAST=contrast))
    assert np.array_equal(np.array(out.visible), np.array(skewed))


@pytest.mark.parametrize("contrast", ["true", "false"])
def test_email_layout_page_stays_untouched(contrast):
    page = _email_layout_page()
    out = preprocess_page(page, Settings(PREPROCESS_CONTRAST=contrast))
    assert np.array_equal(np.array(out.visible), np.array(page))


def test_both_images_share_geometry():
    page = _colored_page()
    out = preprocess_page(page, Settings(PREPROCESS_CONTRAST="true"))
    assert out.visible.size == out.ocr.size == page.size
    assert out.visible.mode == "RGB"
    # Die OCR-Eingabe ist exakt die Graustufen-/CLAHE-Fassung der sichtbaren Ebene.
    assert np.array_equal(np.array(out.ocr), np.array(enhance_contrast(out.visible)))


def test_legacy_deskew_variable_is_ignored():
    s = Settings(_env_file=None, PREPROCESS_DESKEW="true")
    assert not hasattr(s, "preprocess_deskew")
