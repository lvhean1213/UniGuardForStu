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

def _ocr_image(image: object, lang: str) -> tuple[str, str]:
    try:
        import pytesseract
    except ImportError:
        return "", "pytesseract_not_installed"
    try:
        value = pytesseract.image_to_string(image, lang=lang) or ""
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
            ocr_states: list[str] = []
            for page_number, page in enumerate(pdf, 1):
                value = page.get_text("text") or ""
                if not value.strip() and enable_ocr:
                    from PIL import Image
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    image = Image.open(io.BytesIO(pixmap.tobytes("png")))
                    value, state = _ocr_image(image, ocr_lang)
                    ocr_states.append(state)
                if value.strip():
                    chunks.append(value)
                    evidence.append(_ev(file_name, f"Page {page_number}", value))
            text = "\n".join(chunks)
            metadata = {
                "page_count": len(pdf),
                "ocr_enabled": enable_ocr,
                "ocr_status": ocr_states or (["not_needed"] if text.strip() else ["disabled_or_no_text"]),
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
