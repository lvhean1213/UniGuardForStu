from __future__ import annotations
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

class AuditStatus(str, Enum):
    PASS = "PASS"
    WARNING = "WARNING"
    FAIL = "FAIL"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"

@dataclass(slots=True)
class Evidence:
    file_name: str
    locator: str
    excerpt: str = ""

@dataclass(slots=True)
class FieldValue:
    field_name: str
    value: str
    evidence: Evidence

@dataclass(slots=True)
class ParsedDocument:
    file_name: str
    file_type: str
    text: str
    evidence_items: list[Evidence] = field(default_factory=list)
    fields: dict[str, list[FieldValue]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    sha256: str = ""

@dataclass(slots=True)
class Finding:
    code: str
    status: AuditStatus
    title: str
    detail: str
    recommendation: str = ""
    evidence: list[Evidence] = field(default_factory=list)

@dataclass(slots=True)
class AuditReport:
    mode: str
    status: AuditStatus
    findings: list[Finding]
    files_checked: list[str]
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    @property
    def counts(self) -> dict[str, int]:
        return {status.value: sum(1 for item in self.findings if item.status == status) for status in AuditStatus}

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "status": self.status.value, "created_at": self.created_at,
                "files_checked": self.files_checked, "counts": self.counts,
                "findings": [{**asdict(item), "status": item.status.value} for item in self.findings]}

def aggregate_status(findings: list[Finding]) -> AuditStatus:
    if any(x.status == AuditStatus.FAIL for x in findings): return AuditStatus.FAIL
    if any(x.status == AuditStatus.NEEDS_HUMAN_REVIEW for x in findings): return AuditStatus.NEEDS_HUMAN_REVIEW
    if any(x.status == AuditStatus.WARNING for x in findings): return AuditStatus.WARNING
    return AuditStatus.PASS
