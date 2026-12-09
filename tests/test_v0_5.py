from decimal import Decimal

import pytest

from uniguard.checklist import build_checklist, checklist_as_csv, checklist_as_markdown
from uniguard.manual_review import confirm_invoice_payment_pair
from uniguard.models import AuditStatus, Evidence, ParsedDocument


def doc(name, *lines):
    evidence = [Evidence(name, f"Line {i}", line) for i, line in enumerate(lines, 1)]
    return ParsedDocument(name, name.rsplit(".", 1)[-1], "\n".join(lines), evidence_items=evidence)


def test_checklist_marks_uploaded_candidates_and_missing_items():
    documents = [
        doc("电子发票.txt", "电子发票", "发票金额：100"),
        doc("付款凭证.txt", "付款凭证", "支付金额：100"),
    ]
    rows = build_checklist(["发票", "付款凭证", "报销单"], documents)

    assert rows[0]["检查状态"] == "已找到候选文件"
    assert rows[0]["候选文件"] == "电子发票.txt"
    assert rows[1]["检查状态"] == "已找到候选文件"
    assert rows[2]["检查状态"] == "待补充"


def test_checklist_markdown_and_csv_are_download_ready():
    documents = [doc("报销单.txt", "费用报销单")]
    markdown = checklist_as_markdown(["报销单"], documents)
    csv_text = checklist_as_csv(["报销单"], documents)

    assert "\n" in markdown
    assert "报销单.txt" in markdown
    assert csv_text.startswith("\ufeff")
    assert "必交材料,检查状态,候选文件,说明" in csv_text


def test_manual_pair_requires_explicit_user_confirmation():
    with pytest.raises(ValueError, match="必须先核对原始凭证"):
        confirm_invoice_payment_pair(
            {"来源文件": "发票.txt", "金额": "100"},
            {"来源文件": "付款凭证.txt", "金额": "100"},
            user_confirmed=False,
        )


def test_manual_confirmed_pair_equal_amount_remains_human_review():
    finding = confirm_invoice_payment_pair(
        {
            "来源文件": "发票.txt", "金额": "100.00", "订单号": "ORD-1",
            "金额证据位置": "Page 1", "金额原文": "价税合计：100.00",
        },
        {
            "来源文件": "付款凭证.txt", "金额": "100.00", "订单号": "ORD-1",
            "金额证据位置": "Page 2", "金额原文": "支付金额：100.00",
        },
        user_confirmed=True,
    )

    assert finding.code == "RG-MANUAL-PAIR-MATCH"
    assert finding.status == AuditStatus.NEEDS_HUMAN_REVIEW
    assert "不证明付款真实" in finding.detail
    assert len(finding.evidence) == 2


def test_manual_confirmed_pair_reports_amount_and_order_mismatch():
    finding = confirm_invoice_payment_pair(
        {"来源文件": "发票.txt", "金额": "120", "订单号": "ORD-A"},
        {"来源文件": "付款凭证.txt", "金额": "100", "订单号": "ORD-B"},
        user_confirmed=True,
    )

    assert finding.code == "RG-MANUAL-PAIR-DIFF"
    assert finding.status == AuditStatus.NEEDS_HUMAN_REVIEW
    assert "差额 ¥20.00" in finding.detail
    assert "两者不一致" in finding.detail


def test_manual_pair_missing_amount_does_not_become_zero():
    finding = confirm_invoice_payment_pair(
        {"来源文件": "发票.txt", "金额": ""},
        {"来源文件": "付款凭证.txt", "金额": "100"},
        user_confirmed=True,
    )

    assert finding.code == "RG-MANUAL-PAIR-UNKNOWN"
    assert finding.status == AuditStatus.NEEDS_HUMAN_REVIEW


def test_manual_pair_rejects_same_file_for_both_sides():
    with pytest.raises(ValueError, match="不同的文件"):
        confirm_invoice_payment_pair(
            {"来源文件": "same.txt", "金额": "100"},
            {"来源文件": "same.txt", "金额": "100"},
            user_confirmed=True,
        )
