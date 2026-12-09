from uniguard.classifier import classify_document
from uniguard.models import AuditStatus, Evidence, ParsedDocument
from uniguard.policy_drafter import draft_rule_candidates, draft_rule_pack_yaml
from uniguard.rules import RulePackError, evaluate_rule_pack, load_rule_pack

def make_doc(name, text=""):
    evidence = [Evidence(name, "Page 1", text)] if text else []
    return ParsedDocument(name, name.rsplit(".", 1)[-1], text, evidence_items=evidence)

def test_invoice_is_classified_from_filename():
    result = classify_document(make_doc("电子发票.pdf"))
    assert result.document_type in {"invoice", "hotel_invoice"}
    assert result.confidence > 0

def test_unknown_document_requires_review():
    result = classify_document(make_doc("scan_001.pdf", "无可识别文本"))
    assert result.document_type == "unknown"
    assert result.needs_review is True

def test_unconfirmed_rule_pack_never_runs_policy_checks():
    pack = load_rule_pack("""
schema_version: 1
pack_id: test-pack
name: Test
institution: Test University
confirmed: false
rules:
  - id: R1
    type: required_document
    document_type: invoice
    title: Must attach invoice
""")
    findings = evaluate_rule_pack([make_doc("transcript.pdf", "成绩单")], pack)
    assert len(findings) == 1
    assert findings[0].status == AuditStatus.NEEDS_HUMAN_REVIEW

def test_confirmed_rule_pack_checks_required_document():
    pack = load_rule_pack("""
schema_version: 1
pack_id: test-pack
name: Test
institution: Test University
confirmed: true
rules:
  - id: R1
    type: required_document
    document_type: invoice
    title: Must attach invoice
    severity: FAIL
""")
    findings = evaluate_rule_pack([make_doc("transcript.pdf", "成绩单")], pack)
    assert findings[0].status == AuditStatus.FAIL

def test_rule_pack_rejects_unknown_rule_type():
    try:
        load_rule_pack("""
schema_version: 1
pack_id: bad
name: Bad
institution: Test
rules:
  - id: R1
    type: execute_python
    title: unsafe
""")
    except RulePackError:
        return
    raise AssertionError("unknown rule types must be rejected")

def test_policy_drafter_creates_unconfirmed_candidates():
    text = "差旅报销须提供发票和付款凭证。住宿费最高不超过 500 元。"
    candidates = draft_rule_candidates(text, "财务制度.pdf")
    assert {x["document_type"] for x in candidates if x["type"] == "required_document"} >= {"invoice", "payment_proof"}
    assert any(x["type"] == "amount_limit" and x["max_amount"] == "500" for x in candidates)
    yaml_text = draft_rule_pack_yaml(candidates, institution="测试大学", source_file="财务制度.pdf")
    assert "confirmed: false" in yaml_text

def test_confirmed_amount_limit_rule():
    from uniguard.engine import audit_submission
    pack = load_rule_pack("""
schema_version: 1
pack_id: amount-pack
name: Amount policy
institution: Test University
confirmed: true
rules:
  - id: LIMIT-1
    type: amount_limit
    document_type: invoice
    field: 发票金额
    max_amount: 1000
    title: Invoice amount cap
    severity: FAIL
""")
    invoice = make_doc("发票.pdf", "发票金额：1200")
    findings = evaluate_rule_pack([invoice], pack)
    assert any(item.status == AuditStatus.FAIL for item in findings)

def test_required_field_missing_is_not_asserted_as_fact():
    pack = load_rule_pack("""
schema_version: 1
pack_id: field-pack
name: Field policy
institution: Test University
confirmed: true
rules:
  - id: FIELD-1
    type: required_field
    document_type: invoice
    field: 发票金额
    title: Invoice amount required
""")
    findings = evaluate_rule_pack([make_doc("发票.pdf", "这是发票")], pack)
    assert findings[0].status == AuditStatus.NEEDS_HUMAN_REVIEW
