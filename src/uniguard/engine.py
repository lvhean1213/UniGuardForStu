from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from .classifier import classify_documents
from .extraction import extract_all_fields
from .models import AuditReport, AuditStatus, Finding, ParsedDocument, aggregate_status

KEYWORDS = {
    "发票": ("发票", "invoice", "电子票据"),
    "付款凭证": ("付款", "支付记录", "银行回单", "支付凭证", "payment"),
    "会议通知": ("会议通知", "邀请函", "参会通知", "conference notice"),
    "报销单": ("报销单", "费用报销", "reimbursement form"),
    "行程单": ("行程单", "机票", "火车票", "高铁票", "itinerary"),
    "成绩单": ("成绩单", "成绩证明", "transcript"),
    "申请表": ("申请表", "申请书", "application form"),
    "获奖证明": ("获奖证明", "获奖证书", "award certificate"),
}

def matches_required_document(req: str, docs: list[ParsedDocument]) -> bool:
    req = req.strip().lower()
    for doc in docs:
        hay = f"{doc.file_name}\n{doc.text}".lower()
        if req in hay:
            return True
        for canonical, words in KEYWORDS.items():
            if canonical.lower() in req and any(word.lower() in hay for word in words):
                return True
            if any(word.lower() in req for word in words) and any(word.lower() in hay for word in words):
                return True
    return False


# Backwards-compatible private alias for existing integrations.
_matches = matches_required_document

def audit_submission(
    documents: list[ParsedDocument],
    required_documents: list[str] | None = None,
    rule_pack: dict | None = None,
) -> AuditReport:
    findings: list[Finding] = []
    if not documents:
        findings.append(Finding(
            "SG-INPUT-001", AuditStatus.FAIL, "未上传材料", "请至少上传一份待检查文件。"
        ))
    else:
        missing = [
            item for item in (required_documents or [])
            if item.strip() and not matches_required_document(item, documents)
        ]
        findings.append(Finding(
            "SG-MISSING-001" if missing else "SG-MISSING-000",
            AuditStatus.FAIL if missing else AuditStatus.PASS,
            "缺少必需材料" if missing else "必需材料清单检查通过",
            "未识别到：" + "、".join(missing) if missing else f"已检查 {len(required_documents or [])} 项要求。",
            "请补充文件或修订材料名称。" if missing else "",
        ))

        hashes: dict[str, list[str]] = {}
        for doc in documents:
            if doc.sha256:
                hashes.setdefault(doc.sha256, []).append(doc.file_name)
        for names in hashes.values():
            if len(names) > 1:
                findings.append(Finding(
                    "SG-DUPLICATE-001", AuditStatus.WARNING,
                    "发现重复文件", "、".join(names),
                ))

        classifications = classify_documents(documents)
        for doc, classification in zip(documents, classifications):
            if classification.document_type == "unknown":
                status = AuditStatus.NEEDS_HUMAN_REVIEW
                detail = "未能根据文件名和文本关键词识别材料类型。"
            elif classification.needs_review:
                status = AuditStatus.WARNING
                detail = (
                    f"初步类型：{classification.document_type}；"
                    f"启发式分值：{classification.confidence:.2f}；"
                    f"命中词：{'、'.join(classification.matched_terms)}。"
                    "请人工确认分类。"
                )
            else:
                status = AuditStatus.PASS
                detail = (
                    f"识别类型：{classification.document_type}；"
                    f"启发式分值：{classification.confidence:.2f}；"
                    f"命中词：{'、'.join(classification.matched_terms)}。"
                )
            findings.append(Finding(
                "SG-CLASSIFY-001" if status != AuditStatus.PASS else "SG-CLASSIFY-000",
                status, f"材料类型识别：{doc.file_name}", detail,
                "自动分类仅供辅助，请在提交前确认。" if status != AuditStatus.PASS else "",
                doc.evidence_items[:2],
            ))

        extract_all_fields(documents)
        seen: dict[str, list[tuple[ParsedDocument, object]]] = {}
        for doc in documents:
            for field_name, values in doc.fields.items():
                for value in values:
                    seen.setdefault(field_name, []).append((doc, value))
        conflict_found = False
        for field_name, values in seen.items():
            if len({value.value for _, value in values}) > 1:
                conflict_found = True
                findings.append(Finding(
                    "SG-CONSISTENCY-001", AuditStatus.WARNING,
                    f"跨文件字段不一致：{field_name}",
                    "；".join(
                        f"{doc.file_name}（{value.evidence.locator}）：{value.value}"
                        for doc, value in values
                    ),
                    "请核对原始信息并统一文件。",
                    [value.evidence for _, value in values],
                ))
        if not conflict_found:
            findings.append(Finding(
                "SG-CONSISTENCY-000", AuditStatus.PASS,
                "跨文件字段一致性检查通过",
                "当前支持的标签字段中未发现明确冲突。",
            ))

        for doc in documents:
            if doc.file_type in {"png", "jpg", "jpeg", "webp"}:
                findings.append(Finding(
                    "SG-IMAGE-001", AuditStatus.NEEDS_HUMAN_REVIEW,
                    f"图片内容需要人工核验：{doc.file_name}",
                    f"尺寸 {doc.metadata.get('width')} × {doc.metadata.get('height')} px；"
                    "当前不验证图片文字、签字或印章真实性。",
                ))

    if rule_pack is not None:
        from .rules import evaluate_rule_pack
        findings.extend(evaluate_rule_pack(documents, rule_pack))

    return AuditReport(
        "submission", aggregate_status(findings), findings,
        [doc.file_name for doc in documents],
    )

def parse_money(value: str | int | float | Decimal) -> Decimal:
    cleaned = re.sub(r"[¥￥元人民币\s,，]", "", str(value))
    match = re.search(r"-?\d+(?:\.\d{1,2})?", cleaned)
    if not match:
        raise ValueError(f"无法识别金额：{value}")
    try:
        return Decimal(match.group()).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"无效金额：{value}") from exc

def audit_reimbursement(
    documents: list[ParsedDocument],
    *,
    required_documents: list[str] | None = None,
    declared_total: str | None = None,
    item_amounts: list[str] | None = None,
    invoice_payment_pairs: list[tuple[str, str]] | None = None,
    conference_start: str | date | None = None,
    conference_end: str | date | None = None,
    stay_start: str | date | None = None,
    stay_end: str | date | None = None,
    rule_pack: dict | None = None,
    auto_reconcile: bool = False,
) -> AuditReport:
    base = audit_submission(documents, required_documents, rule_pack)
    findings = list(base.findings)

    if declared_total not in (None, ""):
        if item_amounts:
            try:
                total = parse_money(declared_total)
                calculated = sum((parse_money(item) for item in item_amounts), Decimal("0.00"))
                mismatch = total != calculated
                findings.append(Finding(
                    "RG-AMOUNT-001" if mismatch else "RG-AMOUNT-000",
                    AuditStatus.FAIL if mismatch else AuditStatus.PASS,
                    "报销总金额与明细合计不一致" if mismatch else "报销金额加总检查通过",
                    f"填写：¥{total:.2f}；明细：¥{calculated:.2f}；差额：¥{total-calculated:.2f}。",
                ))
            except ValueError as exc:
                findings.append(Finding(
                    "RG-AMOUNT-002", AuditStatus.NEEDS_HUMAN_REVIEW,
                    "金额无法解析", str(exc),
                ))
        else:
            findings.append(Finding(
                "RG-AMOUNT-003", AuditStatus.WARNING,
                "尚未提供报销明细金额", "无法执行自动加总。",
            ))

    for index, (invoice, payment) in enumerate(invoice_payment_pairs or [], 1):
        try:
            invoice_amount, payment_amount = parse_money(invoice), parse_money(payment)
            same = invoice_amount == payment_amount
            findings.append(Finding(
                "RG-PAYMENT-000" if same else "RG-PAYMENT-001",
                AuditStatus.PASS if same else AuditStatus.NEEDS_HUMAN_REVIEW,
                f"第 {index} 笔发票与支付金额核验",
                f"发票：¥{invoice_amount:.2f}；支付：¥{payment_amount:.2f}。"
                + ("" if same else "请核对优惠、分笔支付或退款。"),
            ))
        except ValueError as exc:
            findings.append(Finding(
                "RG-PAYMENT-002", AuditStatus.NEEDS_HUMAN_REVIEW,
                "发票/支付金额无法核验", str(exc),
            ))

    try:
        cs, ce, ss, se = [
            date.fromisoformat(item) if isinstance(item, str) and item else item
            for item in (conference_start, conference_end, stay_start, stay_end)
        ]
        if all((cs, ce, ss, se)):
            invalid = ce < cs or se < ss
            outside = ss < cs or se > ce
            status = (
                AuditStatus.FAIL if invalid
                else AuditStatus.NEEDS_HUMAN_REVIEW if outside
                else AuditStatus.PASS
            )
            findings.append(Finding(
                "RG-DATE-002" if invalid else "RG-DATE-001" if outside else "RG-DATE-000",
                status, "差旅日期范围核验",
                f"会议：{cs} 至 {ce}；住宿：{ss} 至 {se}。"
                + (
                    "日期区间无效。" if invalid
                    else "住宿超出会议日期范围，请依据学校制度人工确认。" if outside
                    else "住宿日期处于会议日期范围内。"
                ),
            ))
    except (ValueError, TypeError) as exc:
        findings.append(Finding(
            "RG-DATE-003", AuditStatus.NEEDS_HUMAN_REVIEW,
            "日期格式无法识别", str(exc),
        ))

    if auto_reconcile:
        from .reconciliation import reconcile_reimbursement
        findings.extend(reconcile_reimbursement(documents))

    return AuditReport(
        "reimbursement", aggregate_status(findings), findings,
        [doc.file_name for doc in documents],
    )
