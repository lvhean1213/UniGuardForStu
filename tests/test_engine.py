from uniguard.engine import audit_reimbursement,audit_submission,parse_money
from uniguard.models import AuditStatus,Evidence,ParsedDocument

def doc(name,text="",sha=""):
    ev=[Evidence(name,f"Line {i}",line) for i,line in enumerate(text.splitlines(),1) if line.strip()]
    return ParsedDocument(name,name.rsplit(".",1)[-1],text,evidence_items=ev,sha256=sha)

def test_missing_documents_fail():
    report=audit_submission([doc("申请表.docx","姓名：张三")],["申请表","成绩单"])
    assert report.status==AuditStatus.FAIL and any(x.code=="SG-MISSING-001" for x in report.findings)

def test_cross_file_name_conflict():
    report=audit_submission([doc("a.txt","姓名：张三"),doc("b.txt","姓名：李四")],[])
    assert any("姓名" in x.title for x in report.findings)

def test_amount_total_passes():
    report=audit_reimbursement([doc("报销单.xlsx")],required_documents=[],declared_total="300",item_amounts=["100","200"])
    assert any(x.code=="RG-AMOUNT-000" for x in report.findings)

def test_amount_total_fails():
    report=audit_reimbursement([doc("报销单.xlsx")],required_documents=[],declared_total="310",item_amounts=["100","200"])
    assert report.status==AuditStatus.FAIL and any(x.code=="RG-AMOUNT-001" for x in report.findings)

def test_invoice_payment_difference_needs_review():
    report=audit_reimbursement([doc("invoice.pdf")],required_documents=[],invoice_payment_pairs=[("1480","1380")])
    assert report.status==AuditStatus.NEEDS_HUMAN_REVIEW

def test_lodging_outside_meeting_window_needs_review():
    report=audit_reimbursement([doc("hotel.pdf")],required_documents=[],conference_start="2026-10-12",conference_end="2026-10-14",stay_start="2026-10-11",stay_end="2026-10-15")
    assert report.status==AuditStatus.NEEDS_HUMAN_REVIEW and any(x.code=="RG-DATE-001" for x in report.findings)

def test_parse_money():
    assert parse_money("￥1,234.50 元")==parse_money("1234.50")
