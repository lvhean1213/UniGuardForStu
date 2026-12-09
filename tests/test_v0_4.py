"""V0.4 checks are based entirely on synthetic invoice and payment records."""
from datetime import date
from decimal import Decimal

from uniguard.models import AuditStatus, Evidence, ParsedDocument
from uniguard.reconciliation import extract_record, reconcile_reimbursement


def doc(name, *lines):
    evidence = [Evidence(name, f"Line {index}", line) for index, line in enumerate(lines, 1)]
    return ParsedDocument(
        name, name.rsplit(".", 1)[-1], "\n".join(lines), evidence_items=evidence
    )


def codes(*docs):
    return {finding.code for finding in reconcile_reimbursement(list(docs))}


def test_chinese_invoice_labels_include_buyer_date_order_and_source():
    record = extract_record(
        doc("电子发票.txt",
            "价税合计（小写）：¥1,234.50",
            "发票号码：01234567890123456789",
            "开票日期：2026年12月09日",
            "购买方名称：某某研究院",
            "销售方名称：某某服务有限公司",
            "商户订单号：ORD-000123")
    )
    assert record.get("amount") == Decimal("1234.50")
    assert record.get("invoice_id") == "01234567890123456789"
    assert record.get("issue_date") == date(2026, 12, 9)
    assert record.get("buyer") == "某某研究院"
    assert record.get("seller") == "某某服务有限公司"
    assert record.get("order_id") == "ORD-000123"
    assert record.ev("order_id")[0].locator == "Line 6"


def test_one_invoice_two_payments_same_order_id_aggregate():
    actual = codes(
        doc("发票1.txt", "发票金额：1000.00", "订单编号：A-100"),
        doc("付款凭证1.txt", "支付金额：600.00", "订单编号：A-100"),
        doc("付款凭证2.txt", "支付金额：400.00", "订单编号：A-100"),
    )
    assert "RG-LINK-ORDER-MATCH" in actual
    assert "RG-LINK-UNMATCHED" not in actual


def test_two_invoices_one_payment_same_order_id_aggregate():
    actual = codes(
        doc("发票1.txt", "发票金额：250.00", "订单编号：B-200"),
        doc("发票2.txt", "发票金额：750.00", "订单编号：B-200"),
        doc("付款凭证1.txt", "支付金额：1000.00", "订单编号：B-200"),
    )
    assert "RG-LINK-ORDER-MATCH" in actual


def test_one_order_mismatched_amount_needs_review_with_evidence():
    findings = reconcile_reimbursement([
        doc("发票1.txt", "发票金额：1000.00", "订单编号：A-100"),
        doc("发票2.txt", "发票金额：200.00", "订单编号：A-100"),
        doc("付款凭证1.txt", "支付金额：600.00", "订单编号：A-100"),
    ])
    finding = next(item for item in findings if item.code == "RG-LINK-ORDER-DIFF")
    assert finding.status == AuditStatus.NEEDS_HUMAN_REVIEW
    assert "600.00" in finding.detail
    assert {ev.file_name for ev in finding.evidence} == {
        "发票1.txt", "发票2.txt", "付款凭证1.txt"
    }


def test_equal_amounts_without_shared_order_id_are_not_linked():
    actual = codes(
        doc("发票1.txt", "发票金额：500.00", "订单编号：AAA-1"),
        doc("发票2.txt", "发票金额：500.00", "订单编号：AAA-2"),
        doc("付款凭证1.txt", "支付金额：500.00", "订单编号：BBB-1"),
        doc("付款凭证2.txt", "支付金额：500.00", "订单编号：BBB-2"),
    )
    assert "RG-LINK-UNMATCHED" in actual
    assert "RG-LINK-ORDER-MATCH" not in actual


def test_duplicate_invoice_number_stops_group_summing():
    actual = codes(
        doc("发票1.txt", "发票金额：100.00", "发票号码：123456789012", "订单编号：ORD-9"),
        doc("发票复印件.txt", "发票金额：100.00", "发票号码：123456789012", "订单编号：ORD-9"),
        doc("付款凭证1.txt", "支付金额：100.00", "订单编号：ORD-9"),
    )
    assert "RG-LINK-DUPLICATE-INVOICE" in actual
    assert "RG-LINK-ORDER-DUPLICATE" in actual
    assert "RG-LINK-ORDER-MATCH" not in actual


def test_duplicate_payment_transaction_stops_group_summing():
    actual = codes(
        doc("发票1.txt", "发票金额：200.00", "订单编号：ORD-P"),
        doc("付款凭证1.txt", "支付金额：100.00", "交易流水号：TR-001", "订单编号：ORD-P"),
        doc("付款凭证2.txt", "支付金额：100.00", "交易流水号：TR-001", "订单编号：ORD-P"),
    )
    assert "RG-LINK-DUPLICATE-PAYMENT" in actual
    assert "RG-LINK-ORDER-DUPLICATE" in actual


def test_missing_amount_does_not_become_zero():
    actual = codes(
        doc("发票1.txt", "发票号码：987654321098", "订单编号：ORD-3"),
        doc("发票2.txt", "发票金额：800.00", "订单编号：ORD-3"),
        doc("付款凭证1.txt", "支付金额：800.00", "订单编号：ORD-3"),
    )
    assert "RG-LINK-ORDER-INCOMPLETE" in actual
    assert "RG-LINK-ORDER-MATCH" not in actual


def test_two_distinct_order_groups_with_one_unmatched_record():
    actual = codes(
        doc("发票1.txt", "发票金额：100", "订单编号：O-1"),
        doc("付款凭证1.txt", "支付金额：100", "订单编号：O-1"),
        doc("发票2.txt", "发票金额：200", "订单编号：O-2"),
        doc("付款凭证2.txt", "支付金额：200", "订单编号：O-2"),
        doc("付款凭证3.txt", "支付金额：999", "订单编号：O-3"),
    )
    assert "RG-LINK-ORDER-MATCH" in actual
    assert "RG-LINK-UNMATCHED" in actual


def test_order_number_not_misread_as_payment_transaction_reference():
    record = extract_record(
        doc("付款凭证.txt", "支付金额：400", "订单编号：A-100")
    )
    assert record.get("order_id") == "A-100"
    assert record.get("transaction_id") is None
