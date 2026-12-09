from __future__ import annotations

import re
from typing import Any
import yaml

from .classifier import DOCUMENT_TYPES

REQUIRED_ACTION = re.compile(r"(?:须|需|应|必须|应当)\s*(?:提供|提交|附上|附|上传|出具)\s*([^。；;\n]{2,60})")
AMOUNT_CAP = re.compile(r"(?:不得超过|不超过|最高不超过|上限为|最高为)\s*[人民币￥¥元\s]*([0-9]+(?:\.[0-9]{1,2})?)\s*元")

def draft_rule_candidates(text: str, source_file: str) -> list[dict[str, Any]]:
    """Extract reviewable candidates only; never treats policy text as active rules."""
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for match in REQUIRED_ACTION.finditer(text):
        clause = match.group(0).strip()
        for document_type, terms in DOCUMENT_TYPES.items():
            if any(term.lower() in clause.lower() for term in terms):
                key = ("required_document", document_type)
                if key not in seen:
                    candidates.append({
                        "id": f"DRAFT-REQ-{len(candidates)+1:03d}",
                        "type": "required_document",
                        "document_type": document_type,
                        "title": f"需提交{document_type}材料",
                        "severity": "FAIL",
                        "source_file": source_file,
                        "source_excerpt": clause,
                        "needs_human_confirmation": True,
                    })
                    seen.add(key)
    for match in AMOUNT_CAP.finditer(text):
        clause = match.group(0).strip()
        candidates.append({
            "id": f"DRAFT-CAP-{len(candidates)+1:03d}",
            "type": "amount_limit",
            "document_type": "invoice",
            "field": "发票金额",
            "max_amount": match.group(1),
            "title": f"候选金额上限：{match.group(1)} 元",
            "severity": "FAIL",
            "source_file": source_file,
            "source_excerpt": clause,
            "needs_human_confirmation": True,
        })
    return candidates

def draft_rule_pack_yaml(candidates: list[dict[str, Any]], *, institution: str, source_file: str) -> str:
    pack = {
        "schema_version": 1,
        "pack_id": "campus-policy-draft",
        "name": "高校制度规则候选包（待人工核验）",
        "institution": institution or "待填写学校名称",
        "policy_source": source_file,
        "confirmed": False,
        "rules": [
            {key: value for key, value in item.items() if key not in {"source_file", "source_excerpt", "needs_human_confirmation"}}
            for item in candidates
        ],
        "review_notes": [
            "本文件由关键词规则从制度文本中提取，仅为候选规则。",
            "请逐条对照原制度核实适用对象、费用类别、例外条款和有效日期。",
            "确认无误后，填写准确的 institution / policy_source，并将 confirmed 改为 true。",
        ],
    }
    return yaml.safe_dump(pack, allow_unicode=True, sort_keys=False)
