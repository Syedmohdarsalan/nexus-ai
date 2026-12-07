"""Fixed experiment with chronological splits, causal features and a frozen operating point."""
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from math import exp, log, nextafter, inf
from random import Random
from statistics import median

from app.models import Invoice
from app.risk import HISTORY_LIMIT, MIN_HISTORY, POLICY_VERSION, assess_invoice


SEED = 271828
VENDORS = 150
TRAIN_DAYS, VALIDATION_DAYS, TEST_DAYS = 48, 16, 16
POSITIVE_SCENARIOS = {"inflated_charge", "omitted_line", "decimal_shift"}
FEATURES = ("log_vendor_ratio", "robust_vendor_deviation", "log_currency_ratio")


@dataclass(frozen=True)
class Sample:
    invoice: Invoice
    scenario: str

    @property
    def positive(self):
        return self.scenario in POSITIVE_SCENARIOS


def generate(seed=SEED):
    rng = Random(seed)
    currencies = ("INR", "USD", "EUR")
    vendors = []
    for index in range(VENDORS):
        currency = currencies[index % len(currencies)]
        # Three separately simulated currency markets, each with small and large vendors.
        lower, upper = (900_000, 70_000_000) if currency == "INR" else (16_000, 1_300_000)
        typical = exp(rng.uniform(log(lower), log(upper)))
        vendors.append((currency, typical, rng.uniform(0.12, 0.42)))

    order = list(range(VENDORS))
    for day in range(TRAIN_DAYS + VALIDATION_DAYS + TEST_DAYS):
        rng.shuffle(order)
        for position, index in enumerate(order):
            currency, typical, variation = vendors[index]
            amount = typical * rng.lognormvariate(0, variation)
            # A hidden business event generates the label. Amount ranges overlap.
            draw = rng.random()
            if draw < 0.025:
                scenario = "inflated_charge"
                amount *= rng.uniform(1.8, 5.0)
            elif draw < 0.040:
                scenario = "omitted_line"
                amount *= rng.uniform(0.16, 0.65)
            elif draw < 0.050:
                scenario = "decimal_shift"
                amount *= rng.choice((0.1, 10.0))
            elif draw < 0.090:
                scenario = "legitimate_bulk"
                amount *= rng.uniform(1.8, 4.2)
            elif draw < 0.110:
                scenario = "legitimate_partial_order"
                amount *= rng.uniform(0.25, 0.65)
            else:
                scenario = "regular"
            invoice_id = day * VENDORS + position + 1
            yield Sample(Invoice(
                id=invoice_id, invoice_number=f"EVAL-{invoice_id:05d}", vendor_name=f"Supplier {index:03d}",
                currency=currency, amount_minor=max(1, round(amount)),
                due_date=date(2026, 1, 1) + timedelta(days=day + 30),
            ), scenario)


def observe(invoices):
    """Calculate both methods' inputs at arrival, then append this invoice to history."""
    vendors = defaultdict(lambda: deque(maxlen=HISTORY_LIMIT))
    currencies = defaultdict(lambda: deque(maxlen=256))
    features, rules = [], []
    for invoice in invoices:
        vendor = vendors[invoice.vendor_name.strip().casefold(), invoice.currency]
        market = currencies[invoice.currency]
        flags = assess_invoice(invoice, list(vendor)).flags
        log_amount = log(invoice.amount_minor)
        currency_delta = log_amount - median(market) if market else 0.0
        vendor_delta = deviation = 0.0
        if len(vendor) >= MIN_HISTORY:
            logs = [log(amount) for amount in vendor]
            center = median(logs)
            scale = max(0.12, 1.4826 * median(abs(x - center) for x in logs))
            vendor_delta = log_amount - center
            deviation = vendor_delta / scale
        features.append((vendor_delta, deviation, currency_delta))
        rules.append(bool(flags))
        vendor.appendleft(invoice.amount_minor)
        market.append(log_amount)
    return features, rules


def threshold_for_budget(scores, target_count):
    scores = sorted(scores, reverse=True)
    if target_count == 0:
        return nextafter(scores[0], inf)
    return scores[target_count - 1]


def metrics(truth, alerts):
    tp = sum(actual and flagged for actual, flagged in zip(truth, alerts, strict=True))
    fp = sum(alerts) - tp
    fn = sum(truth) - tp
    tn = len(truth) - tp - fp - fn
    return {
        "tp": tp, "fn": fn, "fp": fp, "tn": tn, "alerts": tp + fp,
        "precision": round(tp / (tp + fp), 6) if tp + fp else None,
        "recall": round(tp / (tp + fn), 6) if tp + fn else None,
        "false_positive_rate": round(fp / (fp + tn), 6) if fp + tn else None,
    }


def split_summary(samples):
    positives = sum(sample.positive for sample in samples)
    return {"rows": len(samples), "positives": positives, "negatives": len(samples) - positives}


def run():
    from sklearn.ensemble import IsolationForest

    samples = list(generate())
    features, rules = observe(sample.invoice for sample in samples)
    train_end = TRAIN_DAYS * VENDORS
    test_start = train_end + VALIDATION_DAYS * VENDORS
    model = IsolationForest(n_estimators=128, max_samples=256, random_state=SEED, n_jobs=1)
    model.fit(features[:train_end])
    # sklearn assigns lower scores to more anomalous observations. Negate once
    # so the review threshold consistently means "at or above".
    validation = (-model.score_samples(features[train_end:test_start])).tolist()
    budget = sum(rules[train_end:test_start])
    threshold = threshold_for_budget(validation, budget)
    test_scores = (-model.score_samples(features[test_start:])).tolist()
    predictions = [score >= threshold for score in test_scores]
    rules_test = rules[test_start:]
    test = samples[test_start:]

    # Scenario keys and labels are first used here, after predictions are frozen.
    truth = [sample.positive for sample in test]
    scenarios = {}
    for sample, rule_alert, model_alert in zip(test, rules_test, predictions, strict=True):
        count = scenarios.setdefault(sample.scenario, {
            "positive": sample.positive, "support": 0, "rules_alerts": 0, "model_alerts": 0,
        })
        count["support"] += 1
        count["rules_alerts"] += int(rule_alert)
        count["model_alerts"] += int(model_alert)

    return {
        "seed": SEED, "policy_version": POLICY_VERSION, "model": "Isolation Forest",
        "model_config": {"trees": 128, "max_samples": 256, "features": list(FEATURES)},
        "splits": {
            "train": split_summary(samples[:train_end]),
            "validation": split_summary(samples[train_end:test_start]),
            "test": split_summary(test),
        },
        "calibration": {
            "target_alert_rate": round(budget / len(validation), 6), "threshold": threshold,
            "rules_alerts": budget, "model_alerts": sum(score >= threshold for score in validation),
        },
        "methods": {"rules": metrics(truth, rules_test), "isolation_forest": metrics(truth, predictions)},
        "scenarios": dict(sorted(scenarios.items())),
    }
