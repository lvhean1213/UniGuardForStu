from uniguard.engine import audit_reimbursement
from uniguard.models import AuditStatus, Evidence, ParsedDocument
from uniguard.reconciliation import extract_record, reconcile_reimbursement


def doc(name, *lines):
    evidence = [Evidence(name, f"Line {i}", line) for i, line in enumerate(lines, 1)]
    return ParsedDocument(name, name.rsplit(".", 1)[-1], "\n".join(lines), evidence_items=evidence)


def test_extract_invoice_amount_and_source_location():
    record = extract_record(doc("酒店发票.txt", "住宿发票", "发票金额：￥1,480.00", "姓名：张同学"))
    assert record.category == "hotel_invoice"
    assert str(record.get("amount")) == "1480.00"
    assert record.ev("amount")[0].locator == "Line 2"


def test_invoice_payment_difference_is_review_not_fraud():
    files = [
        doc("酒店发票.txt", "酒店发票", "发票金额：1480.00", "姓名：张同学"),
        doc("付款凭证.txt", "付款凭证", "支付金额：1380.00", "姓名：张同学"),
    ]
    findings = reconcile_reimbursement(files)
    diff = next(item for item in findings if item.code == "RG-AUTO-AMOUNT-DIFF")
    assert diff.status == AuditStatus.NEEDS_HUMAN_REVIEW
    assert "100.00" in diff.detail
    assert {ev.file_name for ev in diff.evidence} == {"酒店发票.txt", "付款凭证.txt"}


def test_matching_amounts_remain_candidates():
    findings = reconcile_reimbursement([
        doc("电子发票.txt", "电子发票", "发票金额：200"),
        doc("支付凭证.txt", "支付凭证", "支付金额：200"),
    ])
    item = next(x for x in findings if x.code == "RG-AUTO-AMOUNT-MATCH")
    assert item.status == AuditStatus.NEEDS_HUMAN_REVIEW


def test_multiple_invoices_not_paired_by_order():
    findings = reconcile_reimbursement([
        doc("发票A.txt", "发票金额：100"),
        doc("发票B.txt", "发票金额：200"),
        doc("付款凭证.txt", "支付金额：300"),
    ])
    assert any(x.code == "RG-AUTO-PAIR-REVIEW" for x in findings)
    assert not any(x.code.startswith("RG-AUTO-AMOUNT-") for x in findings)


def test_person_conflict_from_explicit_labels():
    findings = reconcile_reimbursement([
        doc("电子发票.txt", "发票金额：100", "姓名：张同学"),
        doc("付款凭证.txt", "支付金额：100", "姓名：李同学"),
    ])
    person = next(x for x in findings if x.code == "RG-AUTO-PERSON")
    assert person.status == AuditStatus.NEEDS_HUMAN_REVIEW
    assert len(person.evidence) == 2


def test_claimed_total_is_compared_to_invoice_amounts():
    findings = reconcile_reimbursement([
        doc("电子发票.txt", "发票金额：300"),
        doc("报销单.txt", "报销金额：200"),
    ])
    assert any(x.code == "RG-AUTO-CLAIM-DIFF" for x in findings)


def test_conference_lodging_window_outside_requires_review():
    findings = reconcile_reimbursement([
        doc("会议通知.txt", "会议日期：2026-10-12 至 2026-10-14"),
        doc("酒店发票.txt", "发票金额：1480", "入住日期：2026-10-11", "离店日期：2026-10-15"),
    ])
    item = next(x for x in findings if x.code == "RG-AUTO-DATE-REVIEW")
    assert item.status == AuditStatus.NEEDS_HUMAN_REVIEW
    assert {ev.file_name for ev in item.evidence} == {"会议通知.txt", "酒店发票.txt"}


def test_unknown_amount_must_not_turn_into_zero():
    findings = reconcile_reimbursement([
        doc("电子发票.txt", "发票编号：DEMO"),
        doc("支付凭证.txt", "支付金额：200"),
    ])
    assert any(x.code == "RG-AUTO-AMOUNT-UNKNOWN" for x in findings)


def test_optional_engine_integration_preserves_existing_manual_api():
    files = [
        doc("酒店发票.txt", "发票金额：1480"),
        doc("付款凭证.txt", "支付金额：1380"),
    ]
    report = audit_reimbursement(files, required_documents=[], auto_reconcile=True)
    assert report.mode == "reimbursement"
    assert any(f.code == "RG-AUTO-AMOUNT-DIFF" for f in report.findings)
    manual_report = audit_reimbursement(files, required_documents=[], auto_reconcile=False)
    assert not any(f.code.startswith("RG-AUTO-") for f in manual_report.findings)
