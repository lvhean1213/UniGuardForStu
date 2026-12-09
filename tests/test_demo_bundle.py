"""A smoke test using only fictional files committed under examples/."""
from pathlib import Path

from uniguard.engine import audit_reimbursement
from uniguard.models import AuditStatus
from uniguard.parsers import parse_many


def test_synthetic_reimbursement_bundle_has_traceable_review_findings():
    folder = Path(__file__).resolve().parents[1] / "examples" / "demo_reimbursement"
    files = [(path.name, path.read_bytes()) for path in sorted(folder.glob("*.txt"))]
    documents = parse_many(files)
    report = audit_reimbursement(documents, required_documents=[], auto_reconcile=True)
    codes = {item.code for item in report.findings}
    assert "RG-AUTO-AMOUNT-DIFF" in codes
    assert "RG-AUTO-CLAIM" in codes
    assert "RG-AUTO-DATE-REVIEW" in codes
    assert report.status == AuditStatus.NEEDS_HUMAN_REVIEW
    item = next(x for x in report.findings if x.code == "RG-AUTO-AMOUNT-DIFF")
    assert all(evidence.file_name.endswith(".txt") for evidence in item.evidence)
    assert all(evidence.locator.startswith("Line ") for evidence in item.evidence)
