# Invoice anomaly benchmark

On 2,400 held-out synthetic invoices, Isolation Forest identified 96 of 117 injected anomalies and raised 174 false alerts. The production rules identified 47 and raised 209 false alerts. Both methods flagged 266 of the 2,400 earlier validation invoices. The held-out results describe this generator and its simulated event definitions. Production performance would require independently labeled operational data.

| Test result | Rules, policy 1.0 | Isolation Forest |
| --- | ---: | ---: |
| True alerts | 47 | 96 |
| Missed anomalies | 70 | 21 |
| False alerts | 209 | 174 |
| Correctly unflagged invoices | 2,074 | 2,109 |
| Total alerts | 256 | 270 |
| Precision, true alerts / all alerts | 18.36% | 35.56% |
| Recall, detected anomalies / all anomalies | 40.17% | 82.05% |
| False positive rate, false alerts / all ordinary invoices | 9.15% | 7.62% |

The two-sided model identified all 25 decimal shifts and 24 of the 36 omitted lines. The rules caught eight decimal shifts and zero omitted lines. Legitimate spending changes also looked unusual to the model. It flagged 69 of 94 legitimate bulk orders and 31 of 45 legitimate partial orders. Decisions still require business context. [Aggregate results and scenario breakdown](results.json)

## Experiment

The benchmark generates 80 intake days with 150 suppliers each day. Each supplier bills in one of INR, USD and EUR, with its own typical amount and variability. A hidden event alters the amount for simulated inflated charges, omitted lines and decimal shifts. Legitimate bulk and partial orders use overlapping amount ranges. Scenario labels come from those hidden events. Identifiers, labels, dates and hidden supplier parameters are excluded from the model inputs.

| Chronological segment | Invoices | Injected anomalies | Use |
| --- | ---: | ---: | --- |
| First 48 days | 7,200 | 376 | Fit the forest using unlabeled observations |
| Next 16 days | 2,400 | 129 | Set the score threshold to match the rules' observed alert count |
| Final 16 days | 2,400 | 117 | Measure both methods once with the model and threshold frozen |

Each invoice contributes three features at arrival. They are its log amount relative to the supplier's median, its deviation scaled by the supplier's median absolute deviation, and its log amount relative to earlier invoices in the same currency. The windows cover up to 20 earlier supplier-and-currency records and 256 earlier currency records. Supplier features use zero until three observations exist. Each invoice joins its history after scoring, including during the held-out period. The baseline calls the application's actual risk function and counts either rule as an alert.

The forest uses 128 trees, up to 256 records per tree, one worker and seed 271828. Higher anomaly scores receive earlier review. Calibration chooses the score of the last invoice in the validation alert budget and includes ties. Labels are used only to report outcomes after the test predictions are fixed. The suppliers recur across all periods, and the generating process is stable. Performance on new suppliers, changing fraud patterns or real transactions remains unmeasured. [Isolation Forest documentation](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html)

## Reproduce

Run from `backend` in an existing project environment. The recorded run used CPython 3.14.6 on Windows with the pinned evaluation packages. Install these optional packages once. After installation, the benchmark runs offline on generated records and uses an in-memory database configuration. Its default output is aggregate JSON on standard output.

```powershell
.\.venv\Scripts\python.exe -m pip install -r evaluation/requirements.txt
.\.venv\Scripts\python.exe -m evaluation
.\.venv\Scripts\python.exe -m pytest -q evaluation/test_benchmark.py
```

To refresh the versioned artifact, run `.\.venv\Scripts\python.exe -m evaluation --output evaluation/results.json`.
