"""Local-only evidence preview helpers; no file uploads to remote services."""
from __future__ import annotations

import re
from pathlib import Path

from .models import Evidence

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def pdf_page_number(locator: str) -> int | None:
    """Convert a 'Page N' locator to a one-based page number."""
    match = re.fullmatch(r"Page\s+([1-9]\d*)", locator.strip())
    return int(match.group(1)) if match else None


def render_evidence_image(
    evidence: Evidence,
    raw_file: bytes,
    *,
    max_side: int = 1800,
) -> bytes | None:
    """Return a PNG preview of a PDF page or original raster image.

    Returns None for evidence without a supported visual locator. Source material
    must already be supplied by the user to the locally running app.
    """
    suffix = Path(evidence.file_name).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        from io import BytesIO
        from PIL import Image

        with Image.open(BytesIO(raw_file)) as source:
            img = source.convert("RGB")
            img.thumbnail((max_side, max_side))
            output = BytesIO()
            img.save(output, format="PNG")
            return output.getvalue()

    if suffix != ".pdf":
        return None
    page_number = pdf_page_number(evidence.locator)
    if page_number is None:
        return None

    import fitz
    pdf = fitz.open(stream=raw_file, filetype="pdf")
    try:
        if page_number > len(pdf):
            return None
        page = pdf.load_page(page_number - 1)
        factor = min(2.0, max_side / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(factor, factor), alpha=False)
        return pix.tobytes("png")
    finally:
        pdf.close()
