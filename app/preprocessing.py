"""Bildvorverarbeitung pro Seite vor der OCR (siehe PRD §3.1): Kontrast/Graustufen.

Die Funktionen arbeiten auf PIL-Bildern; intern wird für OpenCV nach numpy konvertiert.

Pro Seite entstehen zwei Bilder (`PreparedPage`): die sichtbare Ebene für das Sandwich-PDF
und die Eingabe für die Texterkennung. Die sichtbare Ebene ist das gerenderte Seitenbild
ohne jede Aufbereitung, in Farbe. Die Kontrast-/Graustufenanpassung (CLAHE) wirkt nur auf
die OCR-Eingabe und ändert nur Pixelwerte, nie die Geometrie. Dadurch liegt der Textlayer
deckungsgleich über dem sichtbaren Bild.

Lector dreht Seiten nicht, weder um 90°/180°/270° noch um kleine Winkel:
- Auto-Rotate entfiel, weil das horizontale Projektionsprofil 0° und 180° (bzw. 90° und
  270°) prinzipiell nicht unterscheiden kann. Die Orientierung bestimmt Document AI.
- Deskew entfiel (Change `deskew-entfernen`), weil `cv2.minAreaRect` über alle Textpixel
  bei unregelmäßigem Layout Winkel erfindet: Ein E-Mail-Ausdruck (Paperless #1613) wurde um
  rund 20° verdreht. Alle Eingangswege liefern bereits gerade Seiten (Scanner und iOS-App
  begradigen selbst, digitale PDFs sind gerade).
"""

from __future__ import annotations

from typing import NamedTuple

import cv2
import numpy as np
from PIL import Image

from .config import Settings


def _pil_to_gray(img: Image.Image) -> np.ndarray:
    arr = np.array(img.convert("L"))
    return arr


def enhance_contrast(img: Image.Image) -> Image.Image:
    """Graustufen-Umwandlung mit CLAHE (lokaler Kontrastausgleich)."""
    gray = _pil_to_gray(img)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    out = clahe.apply(gray)
    return Image.fromarray(out)


class PreparedPage(NamedTuple):
    """Aufbereitete Seite: `visible` geht als sichtbare Ebene ins PDF, `ocr` an die Engine.

    Beide Bilder haben dieselbe Geometrie (gleiche Abmessungen, gleiche Lage des Inhalts)."""

    visible: Image.Image
    ocr: Image.Image


def preprocess_page(img: Image.Image, settings: Settings) -> PreparedPage:
    ocr = enhance_contrast(img) if settings.preprocess_contrast else img
    return PreparedPage(visible=img, ocr=ocr)
