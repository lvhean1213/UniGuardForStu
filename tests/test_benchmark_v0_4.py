"""Evaluate scripted synthetic samples only; not a real-world accuracy claim."""
from benchmark.evaluate_v0_4 import evaluate


def test_synthetic_finding_types_match_hand_labeled_scenarios():
    summary = evaluate()
    assert summary["cases"] >= 10
    assert summary["scenario_exact_match"] == 1.0, summary["results"]
    assert summary["finding_type_precision"] == 1.0
    assert summary["finding_type_recall"] == 1.0
