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
