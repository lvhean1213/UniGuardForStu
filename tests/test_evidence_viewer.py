import fitz

from uniguard.evidence_viewer import pdf_page_number, render_evidence_image
from uniguard.models import Evidence


def test_pdf_page_locator_is_strict():
    assert pdf_page_number("Page 2") == 2
    assert pdf_page_number("Line 2") is None
    assert pdf_page_number("Page 0") is None
    assert pdf_page_number("Page 2; other") is None


def test_pdf_page_renders_as_png():
    document = fitz.open()
    page = document.new_page()
    page.insert_text((30, 35), "example")
    content = document.tobytes()
    document.close()
    image = render_evidence_image(Evidence("example.pdf", "Page 1", "example"), content)
    assert image is not None and image.startswith(b"\x89PNG")


def test_pdf_out_of_bounds_page_returns_none():
    document = fitz.open()
    document.new_page()
    content = document.tobytes()
    document.close()
    assert render_evidence_image(Evidence("example.pdf", "Page 99"), content) is None


def test_text_source_has_no_image_preview():
    assert render_evidence_image(Evidence("demo.txt", "Line 1"), b"Hello") is None
