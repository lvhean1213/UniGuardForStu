"""Human-confirmed invoice/payment review helpers.

The software never decides that two documents belong together. The caller must
explicitly confirm the pairing after checking the original files.
"""
from __future__ import annotations

from typing import Mapping

from .engine import parse_money
from .models import AuditStatus, Evidence, Finding


def _source_evidence(record: Mapping[str, object]) -> list[Evidence]:
    file_name = str(record.get("来源文件") or "")
    locator = str(record.get("金额证据位置") or "")
    excerpt = str(record.get("金额原文") or "")
    if file_name and (locator or excerpt):
        return [Evidence(file_name, locator or "金额字段", excerpt)]
    return []


def confirm_invoice_payment_pair(
    invoice: Mapping[str, object],
    payment: Mapping[str, object],
    *,
    user_confirmed: bool,
) -> Finding:
    """Compare amounts only after an explicit user confirmation of the link."""
    if not user_confirmed:
        raise ValueError("必须先核对原始凭证并明确确认两份材料属于同一笔交易。")

    invoice_file = str(invoice.get("来源文件") or "未命名发票")
    payment_file = str(payment.get("来源文件") or "未命名付款凭证")
    invoice_index = invoice.get("文件序号")
    payment_index = payment.get("文件序号")
    same_source = (
        invoice_index is not None and payment_index is not None
        and invoice_index == payment_index
    ) or (
        invoice_index is None and payment_index is None
        and invoice_file == payment_file
    )
    if same_source:
        raise ValueError("发票与付款凭证必须选择不同的文件。")

    invoice_order = str(invoice.get("订单号") or "").strip()
    payment_order = str(payment.get("订单号") or "").strip()
    order_note = ""
    if invoice_order and payment_order:
        if invoice_order.casefold() == payment_order.casefold():
            order_note = f"两份材料中识别的订单号均为 {invoice_order}。"
        else:
            order_note = (
                f"注意：发票订单号为 {invoice_order}，"
                f"付款凭证订单号为 {payment_order}，两者不一致。"
            )
    elif invoice_order or payment_order:
        order_note = "只有一份材料识别到订单号，另一份缺少可比较的订单号。"
    else:
        order_note = "两份材料均未识别到订单号。"

    evidence = _source_evidence(invoice) + _source_evidence(payment)
    try:
        invoice_amount = parse_money(invoice.get("金额") or "")
        payment_amount = parse_money(payment.get("金额") or "")
    except ValueError:
        return Finding(
            "RG-MANUAL-PAIR-UNKNOWN",
            AuditStatus.NEEDS_HUMAN_REVIEW,
            "人工确认配对后仍无法核对金额",
            f"用户已确认候选关联：{invoice_file} ↔ {payment_file}。"
            "至少一份材料缺少有效金额，不能计算差额。" + order_note,
            "请修正金额字段，或直接核对原始凭证。人工确认关联不等于财务真实性验证。",
            evidence,
        )

    difference = invoice_amount - payment_amount
    equal = difference == 0
    return Finding(
        "RG-MANUAL-PAIR-MATCH" if equal else "RG-MANUAL-PAIR-DIFF",
        AuditStatus.NEEDS_HUMAN_REVIEW,
        "人工确认配对：金额一致" if equal else "人工确认配对：金额存在差异",
        f"用户已明确确认候选关联：{invoice_file} ↔ {payment_file}。"
        f"发票金额 ¥{invoice_amount:.2f}；付款金额 ¥{payment_amount:.2f}；"
        f"差额 ¥{difference:.2f}。{order_note}"
        "金额一致不证明付款真实、发票有效或费用符合报销政策。",
        "请继续核对发票原件、支付账户、交易时间、退款/优惠及学校现行报销规则。",
        evidence,
    )
