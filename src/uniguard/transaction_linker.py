"""Transparent, conservative many-document reimbursement linkage.

A shared explicit order ID creates a reviewable *candidate group*, not a verified
transaction. We never pair by upload order, filename similarity or amount alone.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import TYPE_CHECKING

from .models import AuditStatus, Finding

if TYPE_CHECKING:
    from .reconciliation import Record


def _clean(value: object | None) -> str | None:
    if value is None:
        return None
    token = str(value).strip().upper()
    return token if token else None


def _duplicate_finding(
    records: list["Record"], field: str, code: str, title: str
) -> tuple[list[Finding], set[str]]:
    groups: dict[str, list["Record"]] = defaultdict(list)
    for record in records:
        key = _clean(record.get(field))
        if key:
            groups[key].append(record)
    findings: list[Finding] = []
    repeated: set[str] = set()
    for key, group in sorted(groups.items()):
        if len(group) > 1:
            repeated.add(key)
            findings.append(Finding(
                code,
                AuditStatus.NEEDS_HUMAN_REVIEW,
                title,
                f"编号 {key} 出现在 {len(group)} 份文件中："
                + "、".join(record.file_name for record in group)
                + "。可能是重复上传或相同凭证的不同版本，不能重复累计金额。",
                "请人工核对编号及凭证原件。",
                [ev for record in group for ev in record.ev(field)],
            ))
    return findings, repeated


def link_transaction_groups(
    invoices: list["Record"], payments: list["Record"]
) -> list[Finding]:
    """Match explicit order identifiers conservatively and preserve evidence.

    Only non-empty, exact (case-insensitive) order IDs are considered. A group
    result is always NEEDS_HUMAN_REVIEW because an order ID alone cannot prove
    payment authenticity or reimbursability.
    """
    findings: list[Finding] = []
    invoice_duplicates, repeated_invoices = _duplicate_finding(
        invoices, "invoice_id", "RG-LINK-DUPLICATE-INVOICE", "疑似重复发票号码"
    )
    payment_duplicates, repeated_payments = _duplicate_finding(
        payments, "transaction_id", "RG-LINK-DUPLICATE-PAYMENT", "疑似重复付款流水号"
    )
    findings.extend(invoice_duplicates + payment_duplicates)

    by_order: dict[str, dict[str, list["Record"]]] = defaultdict(
        lambda: {"invoice": [], "payment": []}
    )
    for record in invoices:
        order = _clean(record.get("order_id"))
        if order:
            by_order[order]["invoice"].append(record)
    for record in payments:
        order = _clean(record.get("order_id"))
        if order:
            by_order[order]["payment"].append(record)

    linked: set[int] = set()
    for order, group in sorted(by_order.items()):
        inv, pay = group["invoice"], group["payment"]
        if not inv or not pay:
            continue

        candidates = inv + pay
        evidence = [
            ev
            for record in candidates
            for ev in record.ev("order_id", "amount", "invoice_id", "transaction_id")
        ]

        duplicates_present = any(
            _clean(record.get("invoice_id")) in repeated_invoices
            for record in inv if record.get("invoice_id")
        ) or any(
            _clean(record.get("transaction_id")) in repeated_payments
            for record in pay if record.get("transaction_id")
        )
        missing_amounts = any(record.get("amount") is None for record in candidates)
        if duplicates_present:
            code = "RG-LINK-ORDER-DUPLICATE"
            reason = "存在重复发票号码或付款流水号，停止金额加总，防止重复计费。"
        elif missing_amounts:
            code = "RG-LINK-ORDER-INCOMPLETE"
            reason = "至少有一份文件没有识别出明确标注的金额，因此不能核算组内总额。"
        else:
            total_invoice = sum(
                (record.get("amount") for record in inv), Decimal("0.00")
            )
            total_payment = sum(
                (record.get("amount") for record in pay), Decimal("0.00")
            )
            difference = total_invoice - total_payment
            code = (
                "RG-LINK-ORDER-MATCH"
                if difference == Decimal("0.00")
                else "RG-LINK-ORDER-DIFF"
            )
            reason = (
                f"发票合计 ¥{total_invoice:.2f}；付款合计 ¥{total_payment:.2f}；"
                f"差额 ¥{difference:.2f}。"
            )

        findings.append(Finding(
            code,
            AuditStatus.NEEDS_HUMAN_REVIEW,
            f"订单 {order} 的候选凭证组",
            f"识别到 {len(inv)} 份发票和 {len(pay)} 份付款凭证；"
            + reason
            + " 共享订单号仅用于候选分组，不能证明交易真实性或报销资格。",
            "请逐笔核对原始凭证、退款、优惠、拆单及学校报销规则。",
            evidence,
        ))
        linked.update(map(id, candidates))

    outstanding = [
        record for record in invoices + payments
        if id(record) not in linked
    ]
    if outstanding:
        findings.append(Finding(
            "RG-LINK-UNMATCHED",
            AuditStatus.NEEDS_HUMAN_REVIEW,
            "存在未能按订单号关联的票据",
            "、".join(record.file_name for record in outstanding)
            + "。没有相同的明确订单编号，或缺少对应类别的材料；"
            "不按文件顺序及金额相等强行匹配。",
            "补充或核对订单号及原始支付资料。",
            [ev for record in outstanding for ev in record.ev("order_id", "amount")],
        ))

    return findings
