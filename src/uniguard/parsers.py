from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Iterable

from .models import Evidence, ParsedDocument

SUPPORTED_EXTENSIONS = {
    ".pdf", ".docx", ".xlsx", ".csv", ".txt", ".md",
    ".png", ".jpg", ".jpeg", ".webp",
}

class DocumentParseError(ValueError):
    pass

def _ev(name: str, locator: str, text: str) -> Evidence:
    return Evidence(name, locator, " ".join(text.split())[:500])

def _prepare_ocr_image(image: object):
    """Apply lightweight, deterministic preprocessing before Tesseract OCR."""
    from PIL import Image, ImageOps

    prepared = ImageOps.grayscale(image)
    prepared = ImageOps.autocontrast(prepared)
    width, height = prepared.size
    longest = max(width, height)
    if longest and longest < 1600:
        scale = min(4.0, 1600 / longest)
        prepared = prepared.resize(
            (max(1, round(width * scale)), max(1, round(height * scale))),
            resample=Image.Resampling.LANCZOS,
        )
    return prepared


def _ocr_image(image: object, lang: str) -> tuple[str, str]:
    try:
        import pytesseract
    except ImportError:
        return "", "pytesseract_not_installed"
    try:
        prepared = _prepare_ocr_image(image)
        value = pytesseract.image_to_string(
            prepared, lang=lang, config="--oem 3 --psm 6"
        ) or ""
        return value, "success" if value.strip() else "no_text_detected"
    except Exception as exc:
        # Common cause: the Python wrapper exists but the Tesseract binary/language pack is absent.
        return "", f"unavailable: {type(exc).__name__}"

def parse_document(
    file_name: str,
    data: bytes,
    *,
    enable_ocr: bool = False,
    ocr_lang: str = "chi_sim+eng",
) -> ParsedDocument:
    suffix = Path(file_name).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise DocumentParseError(f"Unsupported file type: {suffix}")
    if not data:
        raise DocumentParseError("File is empty")

    text = ""
    evidence: list[Evidence] = []
    metadata: dict = {}
    try:
        if suffix == ".pdf":
            import fitz
            pdf = fitz.open(stream=data, filetype="pdf")
            chunks: list[str] = []
            page_ocr: list[dict[str, object]] = []
            for page_number, page in enumerate(pdf, 1):
                native_text = page.get_text("text") or ""
                native_chars = len("".join(native_text.split()))
                value = native_text
                ocr_text = ""
                ocr_chars = 0
                state = "not_needed" if native_chars >= 40 else "disabled"
                selected_source = "text_layer" if native_chars else "empty"
                # Mixed PDFs can contain a sparse text layer plus a scanned invoice image.
                # Try OCR on sparse pages, not only pages with absolutely no text.
                if enable_ocr and native_chars < 40:
                    from PIL import Image
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    image = Image.open(io.BytesIO(pixmap.tobytes("png")))
                    ocr_text, state = _ocr_image(image, ocr_lang)
                    ocr_chars = len("".join(ocr_text.split()))
                    if ocr_chars > native_chars:
                        value = (
                            native_text.rstrip() + "\n" + ocr_text
                            if native_text.strip() else ocr_text
                        )
                        selected_source = "text_plus_ocr" if native_text.strip() else "ocr"
                    elif native_text.strip():
                        selected_source = "text_layer_sparse"
                    else:
                        selected_source = "ocr_empty"
                page_ocr.append({
                    "page": page_number,
                    "native_char_count": native_chars,
                    "ocr_char_count": ocr_chars,
                    "ocr_status": state,
                    "selected_source": selected_source,
                })
                if value.strip():
                    chunks.append(value)

                # Keep page-level locators but store line-level excerpts. This
                # lets the viewer search exact native PDF text instead of trying
                # to highlight an entire page-sized text dump.
                for line in native_text.splitlines():
                    if line.strip():
                        evidence.append(_ev(file_name, f"Page {page_number}", line))

                # OCR text has no persisted word boxes in this release. Mark its
                # source explicitly so the viewer shows the page without guessing
                # highlight coordinates from OCR reading order.
                if selected_source in {"text_plus_ocr", "ocr"}:
                    for line in ocr_text.splitlines():
                        if line.strip():
                            evidence.append(_ev(file_name, f"Page {page_number} (OCR)", line))
            text = "\n".join(chunks)
            metadata = {
                "page_count": len(pdf),
                "ocr_enabled": enable_ocr,
                "ocr_preprocessing": "grayscale + autocontrast + upscale + Tesseract PSM 6",
                "ocr_status": [item["ocr_status"] for item in page_ocr],
                "ocr_pages": page_ocr,
            }
            pdf.close()
        elif suffix == ".docx":
            from docx import Document
            doc = Document(io.BytesIO(data))
            chunks = []
            for index, paragraph in enumerate(doc.paragraphs, 1):
                if paragraph.text.strip():
                    chunks.append(paragraph.text)
                    evidence.append(_ev(file_name, f"Paragraph {index}", paragraph.text))
            for table_index, table in enumerate(doc.tables, 1):
                for row_index, row in enumerate(table.rows, 1):
                    value = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if value:
                        chunks.append(value)
                        evidence.append(_ev(file_name, f"Table {table_index}, row {row_index}", value))
            text = "\n".join(chunks)
            metadata = {"paragraph_count": len(doc.paragraphs), "table_count": len(doc.tables)}
        elif suffix == ".xlsx":
            from openpyxl import load_workbook
            from openpyxl.utils import get_column_letter
            workbook = load_workbook(io.BytesIO(data), data_only=False, read_only=True)
            chunks = []
            for worksheet in workbook.worksheets:
                for row in worksheet.iter_rows():
                    for cell in row:
                        if cell.value is not None and str(cell.value).strip():
                            value = str(cell.value).strip()
                            chunks.append(value)
                            evidence.append(_ev(
                                file_name,
                                f"{worksheet.title}!{get_column_letter(cell.column)}{cell.row}",
                                value,
                            ))
            metadata = {"sheet_names": workbook.sheetnames}
            workbook.close()
            text = "\n".join(chunks)
        elif suffix in {".csv", ".txt", ".md"}:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("gb18030", errors="replace")
            evidence = [
                _ev(file_name, f"Line {index}", line)
                for index, line in enumerate(text.splitlines(), 1)
                if line.strip()
            ]
            metadata = {"line_count": len(text.splitlines())}
        else:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as image:
                metadata = {
                    "width": image.width,
                    "height": image.height,
                    "format": image.format,
                    "mode": image.mode,
                    "ocr_enabled": enable_ocr,
                    "ocr_preprocessing": (
                        "grayscale + autocontrast + upscale + Tesseract PSM 6"
                        if enable_ocr else "not_enabled"
                    ),
                }
                if enable_ocr:
                    ocr_text, state = _ocr_image(image.copy(), ocr_lang)
                    metadata["ocr_status"] = state
                    text = ocr_text
                    if text.strip():
                        evidence.append(_ev(file_name, "OCR text", text))
                else:
                    metadata["ocr_status"] = "disabled"
            evidence.append(_ev(
                file_name, "Image metadata",
                f"{metadata['width']} x {metadata['height']} px",
            ))
    except DocumentParseError:
        raise
    except Exception as exc:
        raise DocumentParseError(f"Cannot parse {file_name}: {exc}") from exc

    return ParsedDocument(
        file_name,
        suffix.lstrip("."),
        text,
        evidence_items=evidence,
        metadata=metadata,
        sha256=hashlib.sha256(data).hexdigest(),
    )

def parse_many(
    files: Iterable[tuple[str, bytes]],
    *,
    enable_ocr: bool = False,
    ocr_lang: str = "chi_sim+eng",
) -> list[ParsedDocument]:
    return [
        parse_document(name, data, enable_ocr=enable_ocr, ocr_lang=ocr_lang)
        for name, data in files
    ]
