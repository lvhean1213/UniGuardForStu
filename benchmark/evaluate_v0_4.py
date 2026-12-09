"""Synthetic finding-type benchmark for UniGuard transaction linkage.

Use: python -m benchmark.evaluate_v0_4
No real invoices are included. Scores do NOT estimate accuracy on real documents,
OCR scans, institutions or financial systems.
"""
from __future__ import annotations

import json
from pathlib import Path

from uniguard.models import Evidence, ParsedDocument
from uniguard.reconciliation import reconcile_reimbursement

FIXTURE = Path(__file__).with_name("scenarios_v0_4.json")


def evaluate(fixture: Path = FIXTURE) -> dict[str, object]:
    data = json.loads(fixture.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError("Unsupported benchmark format version")

    tp = fp = fn = exact = 0
    outcomes = []
    for scenario in data["scenarios"]:
        documents = []
        for item in scenario["documents"]:
            lines = item["lines"]
            name = item["name"]
            evidence = [
                Evidence(name, f"Line {i}", value)
                for i, value in enumerate(lines, 1) if value.strip()
            ]
            documents.append(
                ParsedDocument(name, name.rsplit(".", 1)[-1], "\n".join(lines),
                               evidence_items=evidence)
            )
        predicted = {
            finding.code
            for finding in reconcile_reimbursement(documents)
            if finding.code.startswith("RG-LINK-")
        }
        expected = set(scenario["expected_codes"])
        true = predicted & expected
        false_positive = predicted - expected
        missed = expected - predicted
        tp += len(true)
        fp += len(false_positive)
        fn += len(missed)
        exact += int(predicted == expected)
        outcomes.append({
            "scenario": scenario["id"],
            "passed": predicted == expected,
            "expected_codes": sorted(expected),
            "predicted_codes": sorted(predicted),
            "extra_codes": sorted(false_positive),
            "missing_codes": sorted(missed),
        })

    return {
        "benchmark": "UniGuard synthetic transaction-linkage finding-type checks",
        "cases": len(outcomes),
        "scenario_exact_match": round(exact / len(outcomes), 4) if outcomes else 0.0,
        "finding_type_precision": round(tp / (tp + fp), 4) if tp + fp else 0.0,
        "finding_type_recall": round(tp / (tp + fn), 4) if tp + fn else 0.0,
        "true_positive_types": tp,
        "false_positive_types": fp,
        "false_negative_types": fn,
        "results": outcomes,
        "warning": (
            "Entirely synthetic, scenario-level finding-type evaluation. "
            "Not representative of OCR quality or real-world reimbursement correctness."
        ),
    }


if __name__ == "__main__":
    result = evaluate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["cases"] and result["scenario_exact_match"] == 1.0 else 1)
