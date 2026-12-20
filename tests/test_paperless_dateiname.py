"""Dateiname aus dem Content-Disposition-Header von Paperless (Vorlage: JAC-Fork)."""

from __future__ import annotations

import pytest

from app.paperless import filename_from_disposition

PAPERLESS = (
    'attachment; filename="2022-08-24 r-tec IT Security GmbH Rechnung 24.08.2022.pdf"; '
    "filename*=utf-8''2022-08-24%20r-tec%20IT%20Security%20GmbH%20Rechnung%2024.08.2022.pdf"
)


@pytest.mark.parametrize(
    ("header", "erwartet"),
    [
        (PAPERLESS, "2022-08-24 r-tec IT Security GmbH Rechnung 24.08.2022.pdf"),
        (
            "attachment; filename=\"Gr?nwald.pdf\"; filename*=utf-8''Gr%C3%BCnwald.pdf",
            "Grünwald.pdf",
        ),
        ('attachment; filename="nur-ascii.pdf"', "nur-ascii.pdf"),
        ("attachment; filename=ohne-anfuehrung.pdf", "ohne-anfuehrung.pdf"),
        ("attachment; filename*=utf-8'de'a%20b.pdf", "a b.pdf"),
        ("attachment; filename=\"x.pdf\"; filename*=bogus''y%C3%BC.pdf", "x.pdf"),
        ("", "7.bin"),
        ("attachment", "7.bin"),
    ],
)
def test_filename_from_disposition(header: str, erwartet: str) -> None:
    assert filename_from_disposition(header, "7.bin") == erwartet
