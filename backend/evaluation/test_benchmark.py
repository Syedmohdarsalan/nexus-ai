from datetime import date
import json
from pathlib import Path

import pytest

from app.models import Invoice
from . import benchmark


def test_metrics_and_inclusive_threshold():
    counts = benchmark.metrics([True, True, False, False, False], [True, False, True, False, True])
    assert (counts["tp"], counts["fn"], counts["fp"], counts["tn"]) == (1, 1, 2, 1)
    assert counts["precision"] == pytest.approx(1 / 3, abs=1e-6)
    assert counts["recall"] == 0.5
    assert benchmark.threshold_for_budget([0.8, 0.4, 0.4, 0.1], 2) == 0.4
    assert benchmark.threshold_for_budget([0.8], 0) > 0.8


def test_earlier_features_and_alerts_are_independent_of_future_rows():
    def invoice(index, amount):
        return Invoice(id=index, invoice_number=str(index), vendor_name="A", currency="USD",
                       amount_minor=amount, due_date=date(2026, 1, 1))

    past = [invoice(i, 100) for i in range(1, 4)]
    past_features, past_rules = benchmark.observe(past)
    features, flags = benchmark.observe([*past, invoice(4, 300), invoice(5, 1_000_000)])
    assert features[:3] == past_features and flags[:3] == past_rules == [False] * 3
    assert flags[3] and features[3][0] > 1


def test_published_holdout_counts_reproduce_without_labels_in_fit():
    pytest.importorskip("sklearn", reason="Install evaluation/requirements.txt to run the trained benchmark.")
    expected = json.loads(Path(__file__).with_name("results.json").read_text(encoding="utf-8"))
    actual = benchmark.run()
    for section in ("splits", "methods", "scenarios"):
        assert actual[section] == expected[section]
    assert actual["calibration"]["threshold"] == pytest.approx(expected["calibration"]["threshold"], abs=1e-10)
    assert actual["calibration"]["rules_alerts"] == actual["calibration"]["model_alerts"] == 266


def test_changing_only_truth_cannot_change_training_or_calibration(monkeypatch):
    pytest.importorskip("sklearn", reason="Install evaluation/requirements.txt to run the trained benchmark.")
    monkeypatch.setattr(benchmark, "VENDORS", 10)
    original = list(benchmark.generate())
    monkeypatch.setattr(benchmark, "generate", lambda: original)
    before = benchmark.run()
    changed = [benchmark.Sample(row.invoice, "regular") for row in original]
    monkeypatch.setattr(benchmark, "generate", lambda: changed)
    after = benchmark.run()
    assert before["calibration"] == after["calibration"]
    assert after["splits"]["test"]["positives"] == 0 < before["splits"]["test"]["positives"]
    for method in before["methods"]:
        assert before["methods"][method]["alerts"] == after["methods"][method]["alerts"]
