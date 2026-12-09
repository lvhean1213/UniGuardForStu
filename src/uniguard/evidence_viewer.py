"""Local-only evidence previews with conservative PDF text highlighting.

Highlights are drawn on an in-memory rendering only. Original uploaded files are
never modified. OCR-only evidence without saved word coordinates is page-level
evidence and is deliberately not assigned guessed highlight rectangles.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from .models import Evidence

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass(frozen=True, slots=True)
class EvidencePreview:
    image_png: bytes | None
    page_number: int | None
    highlighted: bool
    highlight_count: int
    message: str


def pdf_page_number(locator: str) -> int | None:
    """Convert a 'Page N' or 'Page N (OCR)' locator to a one-based page number."""
    match = re.fullmatch(r"Page\s+([1-9]\d*)(?:\s+\(OCR\))?", locator.strip(), re.IGNORECASE)
    return int(match.group(1)) if match else None


def _evidence_lines(excerpt: str) -> list[str]:
    """Return short line-level evidence strings suitable for exact PDF text search."""
    if not excerpt or len(excerpt) > 240:
        return []
    lines = [line.strip() for line in excerpt.splitlines() if line.strip()]
    if not lines or len(lines) > 3 or any(len(line) > 180 for line in lines):
        return []
    return [line for line in lines if len(line) >= 2]


def render_evidence_preview(
    evidence: Evidence,
    raw_file: bytes,
    *,
    max_side: int = 1800,
) -> EvidencePreview:
    """Render an evidence page and highlight only exact searchable PDF text.

    OCR text is not highlighted unless OCR word boxes have been persisted. This
    version intentionally falls back to page-only preview rather than estimating
    OCR coordinates from text order or page layout.
    """
    suffix = Path(evidence.file_name).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        from PIL import Image

        with Image.open(BytesIO(raw_file)) as source:
            image = source.convert("RGB")
            image.thumbnail((max_side, max_side))
            output = BytesIO()
            image.save(output, format="PNG")
            return EvidencePreview(
                output.getvalue(), None, False, 0,
                "已显示原始图片；当前没有可靠的文字框坐标，因此不添加自动高亮。",
            )

    if suffix != ".pdf":
        return EvidencePreview(None, None, False, 0, "当前文件格式不支持页面图像预览。")

    page_number = pdf_page_number(evidence.locator)
    if page_number is None:
        return EvidencePreview(None, None, False, 0, "证据定位信息不包含可识别的 PDF 页码。")

    import fitz

    pdf = fitz.open(stream=raw_file, filetype="pdf")
    try:
        if page_number > len(pdf):
            return EvidencePreview(None, page_number, False, 0, "证据页码超出 PDF 页数。")

        page = pdf.load_page(page_number - 1)
        is_ocr_evidence = "(OCR)" in evidence.locator.upper()
        page_text = page.get_text("text") or ""
        highlight_rects = []

        if is_ocr_evidence:
            message = (
                "该证据来自 OCR 文本；当前未保存 OCR 文字框坐标，"
                "因此只展示对应页面，不推测高亮位置。"
            )
        elif not page_text.strip():
            message = "该 PDF 页面没有可搜索的原生文本层；仅展示原页，不推测高亮位置。"
        else:
            lines = _evidence_lines(evidence.excerpt)
            if not lines:
                message = "证据文本过长或不是行级内容；仅展示原页，不进行宽泛匹配。"
            else:
                for line in lines:
                    try:
                        highlight_rects.extend(page.search_for(line))
                    except Exception:
                        continue

                unique = {}
                for rect in highlight_rects:
                    key = tuple(round(value, 1) for value in (rect.x0, rect.y0, rect.x1, rect.y1))
                    unique[key] = rect
                highlight_rects = list(unique.values())

                if highlight_rects:
                    annotation = page.add_highlight_annot(highlight_rects)
                    annotation.set_colors(stroke=(1.0, 0.82, 0.1))
                    annotation.update()
                    message = (
                        f"已在 PDF 原生文本层中匹配并高亮 {len(highlight_rects)} 处文字。"
                        "高亮仅用于本次预览，不会写回或修改原始文件。"
                    )
                else:
                    message = (
                        "未能在 PDF 原生文本层中精确匹配该证据文本；"
                        "仅展示对应页面，不生成估算高亮。"
                    )

        factor = min(2.0, max_side / max(page.rect.width, page.rect.height))
        pixmap = page.get_pixmap(matrix=fitz.Matrix(factor, factor), alpha=False)
        return EvidencePreview(
            pixmap.tobytes("png"),
            page_number,
            bool(highlight_rects),
            len(highlight_rects),
            message,
        )
    finally:
        pdf.close()


def render_evidence_image(
    evidence: Evidence,
    raw_file: bytes,
    *,
    max_side: int = 1800,
) -> bytes | None:
    """Backward-compatible PNG-only wrapper for existing callers."""
    return render_evidence_preview(evidence, raw_file, max_side=max_side).image_png
