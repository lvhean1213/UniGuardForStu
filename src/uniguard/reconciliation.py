"""Conservative, evidence-backed cross-document reimbursement reconciliation.

All links inferred from filenames/text are *candidates*; equal amounts or names
alone do not prove that two documents refer to the same transaction.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .classifier import classify_document
from .models import AuditStatus, Evidence, Finding, ParsedDocument

# Labels are explicit; do not search arbitrary numbers, which can be invoice IDs,
# quantities, tax rates, or account numbers.
LABELS = {
    "invoice_amount": ("价税合计（小写）", "价税合计(小写)", "合计（小写）", "合计(小写)", "价税合计", "发票金额", "含税金额", "合计金额"),
    "payment_amount": ("支付金额", "实付金额", "付款金额", "支付总额"),
    "claim_amount": ("报销金额", "报销合计", "申请报销金额", "报销总额"),
    "person": ("报销人", "参会人", "旅客姓名", "乘机人", "付款人", "姓名"),
    "invoice_id": ("发票号码", "发票号"),
    "invoice_date": ("开票日期", "发票日期", "填开日期"),
    "buyer_name": ("购买方名称", "购方名称", "购买方", "买方名称"),
    "seller_name": ("销售方名称", "销方名称", "销售方", "卖方名称"),
    "order_id": ("商户订单编号", "商户订单号", "商家订单号", "订单编号", "订单号", "关联订单号"),
    "transaction_id": ("交易流水号", "交易单号", "支付流水号", "支付交易号"),
    "checkin": ("入住日期", "入住时间"),
    "checkout": ("离店日期", "退房日期"),
    "conference_range": ("会议日期", "会议时间"),
}

AMOUNT_RE = re.compile(r"(?<!\d)(?:[¥￥]\s*)?(-?\d{1,12}(?:[,，]\d{3})*(?:\.\d{1,2})?)(?![\d.])")
DATE_RE = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?")
RANGE_SEP = re.compile(r"\s*(?:至|到|~|～|—|–|--)\s*")

@dataclass(frozen=True)
class LocatedValue:
    value: object
    evidence: Evidence

@dataclass
class Record:
    category: str
    file_name: str
    values: dict[str, LocatedValue] = field(default_factory=dict)

    def get(self, name: str):
        item = self.values.get(name)
        return item.value if item else None

    def ev(self, *keys: str) -> list[Evidence]:
        return [self.values[key].evidence for key in keys if key in self.values]

def _field_text(evidence: Evidence, label: str) -> str | None:
    # Work with separate lines/cells and also collapsed PDF page excerpts.
    # A field must have an explicit label and colon/equals sign.
    pattern = re.compile(r"(?<![\w])" + re.escape(label) + r"\s*[:：=＝]\s*(.*)")
    m = pattern.search(evidence.excerpt)
    return m.group(1) if m else None

def _first(doc: ParsedDocument, labels: tuple[str, ...], kind: str) -> LocatedValue | None:
    for label in labels:
        for evidence in doc.evidence_items:
            remaining = _field_text(evidence, label)
            if remaining is None:
                continue
            if kind == "amount":
                # Tesseract can insert whitespace around decimal/group separators
                # (e.g. "128. 50"). Normalize only punctuation-adjacent whitespace
                # for explicitly marked OCR evidence; never join separate digits.
                # The Evidence object retains the exact source excerpt.
                candidate = remaining.lstrip()
                if "ocr" in evidence.locator.casefold():
                    candidate = re.sub(r"(?<=\d)\s*([.,，])\s*(?=\d)", r"\1", candidate)
                match = AMOUNT_RE.match(candidate)
                if match:
                    return LocatedValue(Decimal(match.group(1).replace(",", "").replace("，", "")), evidence)
            elif kind == "date":
                match = DATE_RE.match(remaining.lstrip())
                if match:
                    try:
                        return LocatedValue(date(*map(int, match.groups())), evidence)
                    except ValueError:
                        continue
            elif kind == "range":
                # Check an explicit date range; never infer travel dates from unrelated dates.
                matches = list(DATE_RE.finditer(remaining[:80]))
                if len(matches) >= 2 and RANGE_SEP.search(remaining[matches[0].end():matches[1].start()]):
                    try:
                        a, b = (date(*map(int, m.groups())) for m in matches[:2])
                        return LocatedValue((a, b), evidence)
                    except ValueError:
                        continue
            elif kind == "text":
                match = re.match(r"([^|，,；;：:\n]{2,64})", remaining.strip())
                if match:
                    return LocatedValue(match.group(1).strip(), evidence)
            elif kind == "person":
                match = re.match(r"([^\s，,;；|:：]{1,24})", remaining)
                if match:
                    return LocatedValue(match.group(1).strip(), evidence)
            else:
                match = re.match(r"([A-Za-z0-9_-]{3,48})(?!\w)", remaining)
                if match:
                    return LocatedValue(match.group(1), evidence)
    return None

def extract_record(doc: ParsedDocument) -> Record:
    cls = classify_document(doc)
    record = Record(cls.document_type, doc.file_name)
    if cls.document_type in {"invoice", "hotel_invoice"}:
        types = (
            ("amount", "invoice_amount", "amount"),
            ("person", "person", "person"),
            ("invoice_id", "invoice_id", "id"),
            ("issue_date", "invoice_date", "date"),
            ("buyer", "buyer_name", "text"),
            ("seller", "seller_name", "text"),
            ("order_id", "order_id", "id"),
        )
        if cls.document_type == "hotel_invoice":
            types += (("checkin", "checkin", "date"), ("checkout", "checkout", "date"))
    elif cls.document_type == "payment_proof":
        types = (
            ("amount", "payment_amount", "amount"),
            ("person", "person", "person"),
            ("transaction_id", "transaction_id", "id"),
            ("order_id", "order_id", "id"),
        )
    elif cls.document_type == "reimbursement_form":
        types = (("amount", "claim_amount", "amount"), ("person", "person", "person"))
    elif cls.document_type == "conference_notice":
        types = (("person", "person", "person"), ("conference", "conference_range", "range"))
    else:
        types = ()
    for out_key, label_key, kind in types:
        found = _first(doc, LABELS[label_key], kind)
        if found:
            record.values[out_key] = found
    return record

def reconcile_reimbursement(documents: list[ParsedDocument]) -> list[Finding]:
    """Generate hypotheses and review findings; never auto-approve an expense."""
    records = [extract_record(doc) for doc in documents]
    invoices = [r for r in records if r.category in {"invoice", "hotel_invoice"}]
    payments = [r for r in records if r.category == "payment_proof"]
    forms = [r for r in records if r.category == "reimbursement_form"]
    meetings = [r for r in records if r.category == "conference_notice"]
    findings: list[Finding] = []

    if not any((invoices, payments, forms, meetings)):
        return [Finding("RG-AUTO-NO-DOC", AuditStatus.NEEDS_HUMAN_REVIEW,
                        "自动关联尚无可靠材料", "未识别出发票、付款凭证、报销单或会议通知；请人工确认文件类型。")]

    # Only treat a *single* invoice and *single* payment as a candidate pair.
    # Multiple documents require a proper transaction identifier, not a naive zip.
    if len(invoices) == 1 and len(payments) == 1:
        inv, pay = invoices[0], payments[0]
        ai, ap = inv.get("amount"), pay.get("amount")
        if ai is not None and ap is not None:
            equal = ai == ap
            findings.append(Finding(
                "RG-AUTO-AMOUNT-MATCH" if equal else "RG-AUTO-AMOUNT-DIFF",
                AuditStatus.NEEDS_HUMAN_REVIEW,
                "发票与付款凭证候选关联：" + ("金额一致" if equal else "金额存在差异"),
                f"{inv.file_name} ¥{ai:.2f}；{pay.file_name} ¥{ap:.2f}；"
                f"差额 ¥{ai-ap:.2f}。仅凭两份材料不能确认同一笔交易。",
                "核对订单号、实际支付、优惠、退款或分笔支付情况。",
                inv.ev("amount") + pay.ev("amount"),
            ))
        else:
            findings.append(Finding(
                "RG-AUTO-AMOUNT-UNKNOWN", AuditStatus.NEEDS_HUMAN_REVIEW,
                "无法自动核对发票与支付金额",
                "存在一份发票和一份付款凭证，但至少一份缺少可识别的明确金额字段。",
                evidence=inv.ev("amount") + pay.ev("amount"),
            ))
    elif invoices or payments:
        findings.append(Finding(
            "RG-AUTO-PAIR-REVIEW", AuditStatus.NEEDS_HUMAN_REVIEW,
            "报销凭证尚未可靠配对",
            f"识别到发票 {len(invoices)} 份、付款凭证 {len(payments)} 份；"
            "多对多或单边缺失情形不按排列顺序自动配对。",
            "请核对每笔订单号、支付凭证和发票的对应关系。",
        ))

    # Multi-file matching is only attempted using explicit order identifiers.
    # All resulting groups are review suggestions, not authoritative matches.
    if len(invoices) > 1 or len(payments) > 1:
        from .transaction_linker import link_transaction_groups
        findings.extend(link_transaction_groups(invoices, payments))

    people = [(r.file_name, str(r.get("person")), r.ev("person")[0])
              for r in records if r.get("person") is not None]
    distinct = {person.strip().casefold() for _, person, _ in people}
    if len(distinct) > 1:
        findings.append(Finding(
            "RG-AUTO-PERSON", AuditStatus.NEEDS_HUMAN_REVIEW,
            "材料间人员信息不一致",
            "；".join(f"{file_name}：{person}" for file_name, person, _ in people),
            "请核对不同票据上的人员角色、代付款及报销人信息。",
            [ev for _, _, ev in people],
        ))

    if len(forms) == 1 and invoices:
        claim = forms[0].get("amount")
        amounts = [r.get("amount") for r in invoices]
        invoice_ids = [str(r.get("invoice_id")).strip().upper() for r in invoices if r.get("invoice_id")]
        duplicates = len(invoice_ids) != len(set(invoice_ids))
        if duplicates:
            findings.append(Finding(
                "RG-AUTO-CLAIM-UNSAFE",
                AuditStatus.NEEDS_HUMAN_REVIEW,
                "发票号码重复，暂不计算报销单与发票合计",
                "同一发票号码出现在多份文件中，可能为重复扫描件或同一发票不同版本。",
                "请先排除重复发票，再核算报销金额。",
                forms[0].ev("amount") + [ev for r in invoices for ev in r.ev("invoice_id")],
            ))
        elif claim is not None and all(amount is not None for amount in amounts):
            total = sum(amounts, Decimal("0"))
            findings.append(Finding(
                "RG-AUTO-CLAIM" if claim == total else "RG-AUTO-CLAIM-DIFF",
                AuditStatus.NEEDS_HUMAN_REVIEW,
                "报销单与发票合计候选核对",
                f"报销单 ¥{claim:.2f}；已识别发票合计 ¥{total:.2f}；"
                f"差额 ¥{claim-total:.2f}。可能包含不可报销部分、其他凭证或部分报销。",
                "请确认报销范围及完整票据。",
                forms[0].ev("amount") + [ev for r in invoices for ev in r.ev("amount")],
            ))

    if len(meetings) == 1 and len([r for r in invoices if r.category == "hotel_invoice"]) == 1:
        hotel = next(r for r in invoices if r.category == "hotel_invoice")
        period = meetings[0].get("conference")
        arrival, departure = hotel.get("checkin"), hotel.get("checkout")
        if period is not None and arrival is not None and departure is not None:
            start, end = period
            if start > end or arrival > departure:
                findings.append(Finding(
                    "RG-AUTO-DATE-INVALID", AuditStatus.NEEDS_HUMAN_REVIEW,
                    "会议或住宿日期区间异常", "识别到起止时间倒置，请核对原始材料。",
                    evidence=meetings[0].ev("conference") + hotel.ev("checkin", "checkout"),
                ))
            elif arrival < start or departure > end:
                findings.append(Finding(
                    "RG-AUTO-DATE-REVIEW", AuditStatus.NEEDS_HUMAN_REVIEW,
                    "住宿时间超出会议时间",
                    f"会议 {start}—{end}；住宿 {arrival}—{departure}。",
                    "是否允许提前到达或延后离开，应以学校现行差旅制度为准。",
                    meetings[0].ev("conference") + hotel.ev("checkin", "checkout"),
                ))

    return findings
