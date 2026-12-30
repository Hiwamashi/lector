"""Seitenextraktion: Eingangsdatei → Liste von PIL-Bildern (eine pro Seite).

PDFs werden mit pypdfium2 gerendert (keine System-Abhängigkeiten), mehrseitige TIFFs
über Pillow Frame für Frame gelesen, Einzelbilder direkt geladen.
"""

from __future__ import annotations

import math
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageSequence

from .models import DocType

# Renderauflösung für PDF-Seiten. 200 DPI ist ein guter Kompromiss aus OCR-Qualität
# und Dateigröße (72 DPI = Skalierungsfaktor 1.0).
PDF_RENDER_DPI = 200

# Lange Kante von A4 bei 200 DPI. So klein darf eine reine Scanseite höchstens gerendert werden.
PDF_MIN_LONG_EDGE_PX = 2339

# Stand der Regel in `_render_scale`; geht in den Fingerabdruck der bewahrten OCR-Blöcke ein
# und wird bei jeder Änderung der Regel erhöht.
PDF_RENDER_REGEL = 1


def _render_scale(page: pdfium.PdfPage, dpi: int = PDF_RENDER_DPI) -> float:
    """Skalierungsfaktor für eine Seite.

    Reine Scanseiten (nur Bilder, höchstens unsichtbarer Text) werden nicht über die höchste
    Auflösung ihrer Bilder hinaus gerendert, weil dabei keine Details entstehen — die lange
    Kante erreicht aber mindestens `PDF_MIN_LONG_EDGE_PX`, soweit `dpi` das hergibt. In allen
    anderen und in unklaren Fällen gilt `dpi`.
    """
    standard = dpi / 72.0
    # Anmerkungen (Stempel, Freitext) zeichnet `render` mit, sie sind aber keine Seitenobjekte.
    if pdfium_c.FPDFPage_GetAnnotCount(page.raw) > 0:
        return standard
    resolutions: list[float] = []  # Bildauflösungen in Pixeln je Punkt
    # Nur die oberste Ebene: Formulare können eigene Transformationen enthalten, die Rechnung
    # über ihre Bilder wäre womöglich falsch.
    for obj in page.get_objects(max_depth=1):
        if obj.type == pdfium_c.FPDF_PAGEOBJ_TEXT:
            mode = pdfium_c.FPDFTextObj_GetTextRenderMode(obj.raw)
            if mode != pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE:
                return standard
        elif obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
            metadata = obj.get_metadata()
            # Ein Bild füllt das Einheitsquadrat seiner Matrix; deren Determinante ist seine
            # Fläche in pt², auch wenn es gedreht oder schräg platziert ist.
            matrix = obj.get_matrix()
            area = abs(matrix.a * matrix.d - matrix.b * matrix.c)
            pixels = metadata.width * metadata.height
            if area <= 0 or pixels <= 0:
                return standard
            resolutions.append(math.sqrt(pixels / area))
        else:
            return standard
    if not resolutions:
        return standard
    minimum = PDF_MIN_LONG_EDGE_PX / max(page.get_size())
    return min(standard, max(max(resolutions), minimum))


def render_pdf(path: Path, dpi: int = PDF_RENDER_DPI) -> list[Image.Image]:
    images: list[Image.Image] = []
    pdf = pdfium.PdfDocument(str(path))
    try:
        for page in pdf:
            bitmap = page.render(scale=_render_scale(page, dpi))
            images.append(bitmap.to_pil().convert("RGB"))
            page.close()
    finally:
        pdf.close()
    return images


def load_tiff(path: Path) -> list[Image.Image]:
    images: list[Image.Image] = []
    with Image.open(path) as img:
        for frame in ImageSequence.Iterator(img):
            images.append(frame.convert("RGB"))
    return images


def load_image(path: Path) -> list[Image.Image]:
    with Image.open(path) as img:
        return [img.convert("RGB")]


def count_pages(path: Path, doc_type: DocType) -> int:
    """Seitenzahl ermitteln, ohne eine einzige Seite zu rastern.

    Bewusst getrennt von `extract_pages`: Die Entscheidung, ob ein Dokument überhaupt
    verarbeitet wird, muss fallen, bevor der Arbeitsspeicher für die Bilder draufgeht.
    Für PDF dieselbe Bibliothek wie beim Rendern — eine abweichende Zählung würde nach
    einer Zahl blockieren, die die Extraktion später nicht bestätigt.
    """
    if doc_type == DocType.PDF:
        pdf = pdfium.PdfDocument(str(path))
        try:
            return len(pdf)
        finally:
            pdf.close()
    if doc_type == DocType.TIFF:
        with Image.open(path) as img:
            return getattr(img, "n_frames", 1)
    if doc_type == DocType.IMAGE:
        return 1
    raise ValueError(f"Seitenzählung für doc_type={doc_type} nicht unterstützt")


def extract_pages(path: Path, doc_type: DocType) -> list[Image.Image]:
    if doc_type == DocType.PDF:
        return render_pdf(path)
    if doc_type == DocType.TIFF:
        return load_tiff(path)
    if doc_type == DocType.IMAGE:
        return load_image(path)
    raise ValueError(f"Seitenextraktion für doc_type={doc_type} nicht unterstützt")
