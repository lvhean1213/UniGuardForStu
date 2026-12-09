from __future__ import annotations
import hashlib, io
from pathlib import Path
from typing import Iterable
from .models import Evidence, ParsedDocument
SUPPORTED_EXTENSIONS={".pdf",".docx",".xlsx",".csv",".txt",".md",".png",".jpg",".jpeg",".webp"}
class DocumentParseError(ValueError): pass

def _ev(name, locator, text): return Evidence(name, locator, " ".join(text.split())[:500])

def parse_document(file_name: str, data: bytes) -> ParsedDocument:
    suffix=Path(file_name).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS: raise DocumentParseError(f"Unsupported file type: {suffix}")
    if not data: raise DocumentParseError("File is empty")
    text=""; evidence=[]; metadata={}
    try:
        if suffix==".pdf":
            import fitz
            pdf=fitz.open(stream=data,filetype="pdf"); chunks=[]
            for i,page in enumerate(pdf,1):
                value=page.get_text("text") or ""
                if value.strip(): chunks.append(value); evidence.append(_ev(file_name,f"Page {i}",value))
            text="\n".join(chunks); metadata={"page_count":len(pdf)}; pdf.close()
        elif suffix==".docx":
            from docx import Document
            doc=Document(io.BytesIO(data)); chunks=[]
            for i,p in enumerate(doc.paragraphs,1):
                if p.text.strip(): chunks.append(p.text); evidence.append(_ev(file_name,f"Paragraph {i}",p.text))
            for ti,table in enumerate(doc.tables,1):
                for ri,row in enumerate(table.rows,1):
                    value=" | ".join(c.text.strip() for c in row.cells if c.text.strip())
                    if value: chunks.append(value); evidence.append(_ev(file_name,f"Table {ti}, row {ri}",value))
            text="\n".join(chunks); metadata={"paragraph_count":len(doc.paragraphs),"table_count":len(doc.tables)}
        elif suffix==".xlsx":
            from openpyxl import load_workbook
            from openpyxl.utils import get_column_letter
            wb=load_workbook(io.BytesIO(data),data_only=False,read_only=True); chunks=[]
            for ws in wb.worksheets:
                for row in ws.iter_rows():
                    for cell in row:
                        if cell.value is not None and str(cell.value).strip():
                            value=str(cell.value).strip(); chunks.append(value)
                            evidence.append(_ev(file_name,f"{ws.title}!{get_column_letter(cell.column)}{cell.row}",value))
            metadata={"sheet_names":wb.sheetnames}; wb.close(); text="\n".join(chunks)
        elif suffix in {".csv",".txt",".md"}:
            try: text=data.decode("utf-8-sig")
            except UnicodeDecodeError: text=data.decode("gb18030",errors="replace")
            evidence=[_ev(file_name,f"Line {i}",line) for i,line in enumerate(text.splitlines(),1) if line.strip()]
            metadata={"line_count":len(text.splitlines())}
        else:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as im:
                metadata={"width":im.width,"height":im.height,"format":im.format,"mode":im.mode}
            evidence=[_ev(file_name,"Image metadata",f"{metadata['width']} x {metadata['height']} px")]
    except Exception as exc:
        raise DocumentParseError(f"Cannot parse {file_name}: {exc}") from exc
    return ParsedDocument(file_name,suffix.lstrip("."),text,evidence_items=evidence,metadata=metadata,sha256=hashlib.sha256(data).hexdigest())

from .models import ParsedDocument

def parse_many(files: Iterable[tuple[str,bytes]]) -> list[ParsedDocument]: return [parse_document(name,data) for name,data in files]
