from io import BytesIO

import fitz
from PIL import Image

from uniguard.evidence_viewer import (
    pdf_page_number,
    render_evidence_image,
    render_evidence_preview,
)
from uniguard.models import Evidence


def _text_pdf(text="Invoice total: 100.00"):
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    payload = document.tobytes()
    document.close()
    return payload


def test_pdf_page_locator_is_strict_and_supports_ocr_provenance():
    assert pdf_page_number("Page 2") == 2
    assert pdf_page_number("Page 2 (OCR)") == 2
    assert pdf_page_number("Line 2") is None
    assert pdf_page_number("Page 0") is None
    assert pdf_page_number("Page 2; other") is None


def test_native_pdf_line_is_highlighted_by_exact_text_search():
    payload = _text_pdf()
    preview = render_evidence_preview(
        Evidence("invoice.pdf", "Page 1", "Invoice total: 100.00"), payload
    )

    assert preview.image_png is not None
    assert preview.image_png.startswith(b"\x89PNG")
    assert preview.page_number == 1
    assert preview.highlighted is True
    assert preview.highlight_count >= 1
    assert "原生文本层" in preview.message


def test_ocr_evidence_uses_page_only_fallback_without_guessed_coordinates():
    document = fitz.open()
    page = document.new_page()
    image = Image.new("RGB", (300, 400), "white")
    stream = BytesIO()
    image.save(stream, format="PNG")
    page.insert_image(page.rect, stream=stream.getvalue())
    payload = document.tobytes()
    document.close()

    preview = render_evidence_preview(
        Evidence("scanned.pdf", "Page 1 (OCR)", "价税合计：100.00"), payload
    )

    assert preview.image_png is not None
    assert preview.page_number == 1
    assert preview.highlighted is False
    assert "未保存 OCR 文字框坐标" in preview.message


def test_pdf_without_native_text_layer_falls_back_to_page_only():
    document = fitz.open()
    document.new_page()
    payload = document.tobytes()
    document.close()

    preview = render_evidence_preview(
        Evidence("scan.pdf", "Page 1", "Amount: 100.00"), payload
    )

    assert preview.image_png is not None
    assert preview.highlighted is False
    assert "没有可搜索的原生文本层" in preview.message


def test_long_page_excerpt_is_not_used_for_broad_highlighting():
    payload = _text_pdf()
    excerpt = "Invoice total: 100.00\n" + ("unrelated page text " * 20)
    preview = render_evidence_preview(
        Evidence("invoice.pdf", "Page 1", excerpt), payload
    )

    assert preview.image_png is not None
    assert preview.highlighted is False
    assert "证据文本过长" in preview.message


def test_unmatched_text_shows_page_without_invented_highlight():
    payload = _text_pdf()
    preview = render_evidence_preview(
        Evidence("invoice.pdf", "Page 1", "A phrase not present in this PDF"), payload
    )

    assert preview.image_png is not None
    assert preview.highlighted is False
    assert "未能在 PDF 原生文本层中精确匹配" in preview.message


def test_highlight_preview_never_modifies_original_pdf_bytes():
    payload = _text_pdf()
    original = bytes(payload)
    render_evidence_preview(
        Evidence("invoice.pdf", "Page 1", "Invoice total: 100.00"), payload
    )

    assert payload == original
    source = fitz.open(stream=payload, filetype="pdf")
    try:
        assert source[0].first_annot is None
    finally:
        source.close()


def test_pdf_out_of_bounds_page_returns_none():
    document = fitz.open()
    document.new_page()
    content = document.tobytes()
    document.close()
    preview = render_evidence_preview(Evidence("example.pdf", "Page 99"), content)
    assert preview.image_png is None
    assert "超出 PDF 页数" in preview.message


def test_text_source_has_no_image_preview():
    preview = render_evidence_preview(Evidence("demo.txt", "Line 1"), b"Hello")
    assert preview.image_png is None


def test_legacy_png_api_remains_available():
    payload = _text_pdf()
    image = render_evidence_image(Evidence("example.pdf", "Page 1"), payload)
    assert image is not None and image.startswith(b"\x89PNG")
