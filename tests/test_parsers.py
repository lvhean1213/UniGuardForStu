from io import BytesIO
from openpyxl import Workbook
from PIL import Image
from docx import Document
from uniguard.parsers import parse_document

def test_docx_paragraph_and_table():
    doc=Document(); doc.add_paragraph("姓名：张三"); table=doc.add_table(rows=1,cols=2); table.cell(0,0).text="项目编号"; table.cell(0,1).text="PRJ-001"
    stream=BytesIO(); doc.save(stream); parsed=parse_document("application.docx",stream.getvalue())
    assert "姓名：张三" in parsed.text and "PRJ-001" in parsed.text

def test_xlsx_cell_locator():
    wb=Workbook(); ws=wb.active; ws.title="报销单"; ws["A1"]="报销金额：300"
    stream=BytesIO(); wb.save(stream); parsed=parse_document("reimbursement.xlsx",stream.getvalue())
    assert parsed.evidence_items[0].locator=="报销单!A1"

def test_image_dimensions():
    image=Image.new("RGB",(295,413),"white"); stream=BytesIO(); image.save(stream,format="PNG")
    parsed=parse_document("photo.png",stream.getvalue())
    assert parsed.metadata["width"]==295 and parsed.metadata["height"]==413

def test_image_ocr_can_be_enabled_without_tesseract_binary(monkeypatch):
    import sys
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, "pytesseract", SimpleNamespace(
        image_to_string=lambda image, lang, config=None: "姓名：张三"
    ))
    image = Image.new("RGB", (400, 300), "white")
    stream = BytesIO()
    image.save(stream, format="PNG")
    parsed = parse_document("scan.png", stream.getvalue(), enable_ocr=True)
    assert "姓名：张三" in parsed.text
    assert parsed.metadata["ocr_status"] == "success"



def test_ocr_preprocessing_grayscales_and_upscales_small_images(monkeypatch):
    import sys
    from types import SimpleNamespace

    observed = {}

    def fake_ocr(image, lang, config=None):
        observed["mode"] = image.mode
        observed["size"] = image.size
        observed["config"] = config
        return "价税合计：100.00"

    monkeypatch.setitem(sys.modules, "pytesseract", SimpleNamespace(image_to_string=fake_ocr))
    image = Image.new("RGB", (400, 200), "white")
    stream = BytesIO()
    image.save(stream, format="PNG")
    parsed = parse_document("small_scan.png", stream.getvalue(), enable_ocr=True)

    assert parsed.text == "价税合计：100.00"
    assert observed["mode"] == "L"
    assert max(observed["size"]) == 1600
    assert observed["config"] == "--oem 3 --psm 6"


def test_sparse_text_pdf_uses_ocr_fallback(monkeypatch):
    import sys
    import fitz
    from types import SimpleNamespace

    monkeypatch.setitem(sys.modules, "pytesseract", SimpleNamespace(
        image_to_string=lambda image, lang, config=None: (
            "发票号码：123456789012\n价税合计：200.00"
        )
    ))
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Header")
    payload = pdf.tobytes()
    pdf.close()

    parsed = parse_document("mixed_invoice.pdf", payload, enable_ocr=True)

    assert "发票号码：123456789012" in parsed.text
    assert parsed.metadata["ocr_pages"][0]["native_char_count"] < 40
    assert parsed.metadata["ocr_pages"][0]["selected_source"] == "text_plus_ocr"
    assert parsed.metadata["ocr_pages"][0]["ocr_status"] == "success"



def test_pdf_parser_emits_line_level_evidence_with_page_locator():
    import fitz

    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Invoice total: 100.00")
    page.insert_text((72, 100), "Invoice number: INV-001")
    payload = pdf.tobytes()
    pdf.close()

    parsed = parse_document("invoice.pdf", payload)
    evidence = [item for item in parsed.evidence_items if item.locator == "Page 1"]

    assert any(item.excerpt == "Invoice total: 100.00" for item in evidence)
    assert any(item.excerpt == "Invoice number: INV-001" for item in evidence)
    assert all(len(item.excerpt) < 100 for item in evidence)


def test_ocr_pdf_evidence_is_marked_without_claiming_text_coordinates(monkeypatch):
    import sys
    import fitz
    from types import SimpleNamespace

    monkeypatch.setitem(sys.modules, "pytesseract", SimpleNamespace(
        image_to_string=lambda image, lang, config=None: (
            "Invoice total: 100.00\nInvoice number: INV-001"
        )
    ))
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Header")
    payload = pdf.tobytes()
    pdf.close()

    parsed = parse_document("scanned_invoice.pdf", payload, enable_ocr=True)
    ocr_evidence = [item for item in parsed.evidence_items if item.locator == "Page 1 (OCR)"]

    assert any(item.excerpt == "Invoice total: 100.00" for item in ocr_evidence)
    assert any(item.excerpt == "Invoice number: INV-001" for item in ocr_evidence)
