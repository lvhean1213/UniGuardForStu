from __future__ import annotations

from typing import Any
import yaml

from .classifier import classify_documents
from .engine import parse_money
from .extraction import extract_all_fields
from .models import AuditStatus, Evidence, Finding, ParsedDocument

ALLOWED_TYPES = {"required_document", "required_field", "amount_limit"}
ALLOWED_STATUSES = {"FAIL", "WARNING", "NEEDS_HUMAN_REVIEW"}
TYPE_COMPATIBILITY = {"invoice": {"invoice", "hotel_invoice"}}
VALID_DOCUMENT_TYPES = {
    "hotel_invoice", "travel_ticket", "conference_notice", "payment_proof",
    "reimbursement_form", "transcript", "application_form", "award_certificate",
    "identity_document", "invoice",
}

class RulePackError(ValueError):
    """Raised when a campus rule pack is malformed or unsafe to apply."""

def load_rule_pack(source: str | bytes) -> dict[str, Any]:
    if isinstance(source, bytes):
        source = source.decode("utf-8-sig")
    try:
        data = yaml.safe_load(source)
    except yaml.YAMLError as exc:
        raise RulePackError(f"YAML 格式错误：{exc}") from exc
    if not isinstance(data, dict):
        raise RulePackError("规则包必须是 YAML 对象。")
    if data.get("schema_version") != 1:
        raise RulePackError("不支持的 schema_version；当前仅支持版本 1。")
    for key in ("pack_id", "name", "institution", "rules"):
        if key not in data:
            raise RulePackError(f"规则包缺少必填字段：{key}")
    if not isinstance(data["rules"], list):
        raise RulePackError("rules 必须是列表。")
    if not isinstance(data.get("confirmed", False), bool):
        raise RulePackError("confirmed 必须为布尔值。")
    seen: set[str] = set()
    for index, rule in enumerate(data["rules"], 1):
        if not isinstance(rule, dict):
            raise RulePackError(f"第 {index} 条规则必须是对象。")
        for key in ("id", "type", "title"):
            if not rule.get(key):
                raise RulePackError(f"第 {index} 条规则缺少 {key}。")
        if rule["id"] in seen:
            raise RulePackError(f"规则 ID 重复：{rule['id']}")
        seen.add(rule["id"])
        if rule["type"] not in ALLOWED_TYPES:
            raise RulePackError(f"不支持的规则类型：{rule['type']}")
        severity = rule.get("severity", "FAIL")
        if severity not in ALLOWED_STATUSES:
            raise RulePackError(f"无效 severity：{severity}")
        if rule["type"] in {"required_document", "required_field", "amount_limit"}:
            doc_type = rule.get("document_type")
            if doc_type not in VALID_DOCUMENT_TYPES:
                raise RulePackError(f"规则 {rule['id']} 的 document_type 无效。")
        if rule["type"] == "amount_limit":
            if "max_amount" not in rule:
                raise RulePackError(f"金额上限规则 {rule['id']} 缺少 max_amount。")
            try:
                parse_money(rule["max_amount"])
            except ValueError as exc:
                raise RulePackError(str(exc)) from exc
            if not rule.get("field"):
                raise RulePackError(f"金额上限规则 {rule['id']} 缺少 field。")
    return data

def _status(value: str) -> AuditStatus:
    return AuditStatus(value)

def evaluate_rule_pack(documents: list[ParsedDocument], pack: dict[str, Any]) -> list[Finding]:
    if not pack.get("confirmed", False):
        return [Finding(
            "RULEPACK-UNCONFIRMED", AuditStatus.NEEDS_HUMAN_REVIEW,
            "高校规则包尚未人工确认",
            f"规则包“{pack.get('name', pack.get('pack_id'))}”尚未标记 confirmed: true。请对照学校现行制度核实每条规则后再启用。",
            "不要将系统提取的候选规则直接当作学校正式政策。",
        )]
    classifications = classify_documents(documents)
    by_type: dict[str, list[tuple[ParsedDocument, Any]]] = {}
    for document, classification in zip(documents, classifications):
        by_type.setdefault(classification.document_type, []).append((document, classification))
    extract_all_fields(documents)
    findings: list[Finding] = []
    for rule in pack["rules"]:
        rule_id = rule["id"]
        severity = _status(rule.get("severity", "FAIL"))
        doc_type = rule.get("document_type")
        compatible_types = TYPE_COMPATIBILITY.get(doc_type, {doc_type})
        matches = [pair for category in compatible_types for pair in by_type.get(category, [])]
        if rule["type"] == "required_document":
            if matches:
                doc, classification = matches[0]
                status = AuditStatus.NEEDS_HUMAN_REVIEW if classification.needs_review else AuditStatus.PASS
                findings.append(Finding(
                    f"RULE-{rule_id}", status, rule["title"],
                    f"已初步识别到 {doc_type}：{doc.file_name}（启发式分值 {classification.confidence:.2f}）。",
                    "分类置信度不足，请人工确认材料类型。" if classification.needs_review else "",
                    doc.evidence_items[:2],
                ))
            else:
                uncertain = any(item.document_type == "unknown" or item.needs_review for item in classifications)
                status = AuditStatus.NEEDS_HUMAN_REVIEW if uncertain else severity
                findings.append(Finding(
                    f"RULE-{rule_id}", status, rule["title"],
                    f"未能可靠识别 {doc_type} 类型材料。" if uncertain else f"未找到规则要求的材料类型：{doc_type}。",
                    "请确认文件是否缺失，或手动确认未被自动识别的文件。",
                ))
        elif rule["type"] == "required_field":
            if not matches:
                findings.append(Finding(
                    f"RULE-{rule_id}", AuditStatus.NEEDS_HUMAN_REVIEW, rule["title"],
                    f"尚未识别到 {doc_type}，无法检查字段 {rule['field']}。",
                ))
                continue
            field_name = rule["field"]
            values = [(doc, value) for doc, _ in matches for value in doc.fields.get(field_name, [])]
            if values:
                findings.append(Finding(
                    f"RULE-{rule_id}", AuditStatus.PASS, rule["title"],
                    f"已在材料中识别到字段 {field_name}。",
                    evidence=[value.evidence for _, value in values[:3]],
                ))
            else:
                findings.append(Finding(
                    f"RULE-{rule_id}", AuditStatus.NEEDS_HUMAN_REVIEW, rule["title"],
                    f"未能自动定位字段 {field_name}。这可能是字段缺失，也可能是当前标签提取器尚不支持该写法。",
                    "请打开原文件人工确认，不要仅凭自动识别结果认定材料缺失。",
                ))
        elif rule["type"] == "amount_limit":
            if not matches:
                findings.append(Finding(
                    f"RULE-{rule_id}", AuditStatus.NEEDS_HUMAN_REVIEW, rule["title"],
                    f"未识别到 {doc_type}，无法核验金额上限。",
                ))
                continue
            field_name = rule["field"]
            values = [(doc, value) for doc, _ in matches for value in doc.fields.get(field_name, [])]
            if not values:
                findings.append(Finding(
                    f"RULE-{rule_id}", AuditStatus.NEEDS_HUMAN_REVIEW, rule["title"],
                    f"无法从 {doc_type} 中提取金额字段 {field_name}。",
                ))
                continue
            limit = parse_money(rule["max_amount"])
            for doc, value in values:
                try:
                    amount = parse_money(value.value)
                    exceeded = amount > limit
                    findings.append(Finding(
                        f"RULE-{rule_id}", severity if exceeded else AuditStatus.PASS,
                        rule["title"],
                        f"{doc.file_name}：识别金额 ¥{amount:.2f}；规则上限 ¥{limit:.2f}。",
                        "请核对适用的费用类别、例外条款和制度有效期。" if exceeded else "",
                        [value.evidence],
                    ))
                except ValueError:
                    findings.append(Finding(
                        f"RULE-{rule_id}", AuditStatus.NEEDS_HUMAN_REVIEW, rule["title"],
                        f"无法解析 {doc.file_name} 中的金额：{value.value}。",
                        evidence=[value.evidence],
                    ))
    return findings
