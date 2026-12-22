# TraceRoot

Latency regression analysis for HTTP service chains using exclusive span attribution, validated trace topology, and exact disk-backed cohort comparison.

[Local release validation](docs/RELEASE_VALIDATION_20261221.md)

## Measured results

| Experiment | Result |
|---|---|
| Real HTTP scale (four local shards) | 1,000,004 root requests; 8,000,032 measured spans |
| Disk-backed analysis | 59K spans/s; 33 MiB peak analyzer RSS per comparison |
| Controlled delay localization | 1,000/1,000 correct vs 130/1,000 inclusive-time ranking; 0/250 control alarms |
| Eight independent local services | 7,500 requests, 60,000 spans; 468/500 sleep and 396/500 CPU faults correctly localized; 42/250 control alarms |

[Scale methodology and reproducibility](docs/REAL_HTTP_SCALE_20261221.md) · [Multi-process experiment](docs/MULTIPROCESS_CHAIN.md) · [Raw evidence and manifests](evidence/)

TraceRoot validates request/span relationships, attributes exclusive service time, and reports measured contributors with evidence IDs. The streaming comparison uses SQLite for trace identity and exact medians. When trace topology or clocks are incomparable, the analyzer abstains.

## Reproduce

Python 3.10+ (standard library only); C++ demonstration requires Linux and g++:

```bash
# Offline synthetic fixtures
PYTHONPATH=src python3 -m traceroot --compare \
  fixtures/regression/baseline.jsonl fixtures/regression/db_slow.jsonl

# Actual loopback Python frontend + C++17 backend (no external traffic)
mkdir -p build
g++ -O2 -std=c++17 -Wall -Wextra -Wpedantic \
  examples/cpp_backend.cpp -o build/cpp_backend
python3 scripts/reproduce_http_regression.py --cpp-backend build/cpp_backend \
  --output lab-output/real-http-regression

# All regression, negative-evidence, and real-socket tests
python3 -m unittest discover -s tests -v

# Label-withheld, real-socket evaluation (4 classes x 3 seeded repetitions)
python3 scripts/evaluate_blind_cases.py --cpp-backend build/cpp_backend \
  --output lab-output/blind-evaluation --seeds 11 23 37 --requests 4
```

The local experiment injects backend CPU work, frontend CPU work and a no-regression control. Seven independent requests are collected per cohort; reports include verified event IDs, source SHA-256, measured CPU time and explicit limits. A separate label-withheld test evaluates backend, frontend, no-regression and subthreshold cases; mismatched span topology now causes abstention rather than confident misattribution. [Experimental evidence and reasoning](docs/REAL_HTTP_EVIDENCE.md) · [Label-withheld evaluation and limits](docs/BLIND_EVALUATION.md) · [Captured sample SHA-256 manifest](evidence/real-http-cpp/SHA256SUMS).

**Clock-source limitation:** Cross-host `CLOCK_MONOTONIC` spans cannot be subtracted safely. The analyzer now checks an optional per-span `clock_host_id` for consistency and rejects mixed/partially identified trace hosts. Untagged legacy traces remain explicitly marked as an *assumed*, unverified single-host clock. [Clock provenance and adversarial tests](docs/CLOCK_PROVENANCE.md).

**Latest evidence audit (2026-11-10):** The comparison now abstains if the baseline reports an explicit monotonic clock-host identity but the candidate assumes an unverified origin (or vice versa). Legacy all-untagged analysis remains explicitly marked unverified. [Cross-cohort counterexample](docs/CLOCK_COHORT_AUDIT.md).

**New real localhost HTTP audit (2026-11-10):** Captured 28 actual client requests and 56 linked spans through a Python frontend→backend over TCP. Independently injected backend/frontend CPU work was attributed to the measured contributor; the unchanged control stayed negative; deliberately withheld host-clock provenance caused abstention. These are single-host controlled injections, **not production distributed root-cause discovery**. [Reproduce and inspect actual JSONL evidence](docs/LIVE_HTTP_PROVENANCE_20261110.md).

**Cross-host performance comparisons (2026-11-10).** The analyzer now marks observed latency deltas as potentially confounded when the baseline and candidate report different host identities. Within-trace duration arithmetic remains valid, but a changed host does not isolate a software regression. [Evidence and counterexamples](docs/CROSS_HOST_COHORTS_20261110.md).

**New concurrency safety check (2026-11-17):** The comparator now detects overlapping sibling spans. It abstains on parallel fan-out rather than treating summed exclusive service time as a validated end-to-end critical-path explanation. A new [synthetic three-service adversarial regression suite](docs/PARALLEL_FANOUT.md) covers serial positive and concurrent negative cases. These additions have not been validated on production distributed traces.

## Why this project exists

When a multi-service request becomes slower, parent span duration alone is a poor diagnosis: it includes downstream time. TraceRoot validates span containment and subtracts the **union of child intervals** to avoid double-counting, then screens comparable cohorts using published median thresholds. A ranked contributor is an *investigation target*, not causal proof. The comparator also fingerprints the **full rooted call tree**, so moving a child between two same-named service spans no longer yields a false comparable-cohort claim. [Adversarial counterexample](docs/TOPOLOGY_COMPARABILITY.md).

Route Incident Lab separately covers network datapaths, kernel routing failures, UDP backpressure and low-latency trade-offs. TraceRoot focuses on application/service diagnosis and evidence integrity; it does **not** duplicate the routing lab.

No employer/customer data, paid APIs, hosted CI, GitHub Actions or autonomous system changes. The optional future LLM/agent layer is **not implemented**.
