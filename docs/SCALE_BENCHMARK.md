# Synthetic scale benchmark (not HTTP load testing)

This research branch adds `scripts/scale_trace_benchmark.py`, an offline,
bounded-memory generator and JSONL stream validator. **The generated rows are
synthetic and must never be reported as actual HTTP requests, production spans,
or successful root-cause diagnosis.** This is only a first step toward a real
million-request benchmark.

## Reproduce locally

```bash
python3 -m unittest discover -s tests -p 'test_scale_trace_benchmark.py' -v
python3 scripts/scale_trace_benchmark.py --requests 1000 --spans-per-request 5 --services 5
# optional larger run: ensure available disk space (~GBs), no CI required
python3 scripts/scale_trace_benchmark.py --requests 1000000 --spans-per-request 5 --services 5 --output lab-output/synthetic-1m
```

Reports record generation and validation throughput, SHA-256, size, Python
version, and Python-traced peak allocations. File-system cache and native
allocation are not fully captured. Data generated here has a serial span chain
with identical synthetic host identities. It does **not** exercise cross-host
clock synchronization, real network transport, concurrent fan-out, or the
TraceRoot end-to-end regression classifier.

## Current limitation and next engineering steps

- Existing `read_events` reads one file into memory and enforces an 8 MB limit.
- `summarize_traces` constructs all trace groups at once.
- `compare_runs` materializes summaries for every trace.
- The real localhost HTTP experiment is capped at 100 requests per cohort.
- A legitimate 1M HTTP / 5M span claim requires a separate network-load harness,
  real span instrumentation, bounded ingestion, full analyzer evaluation,
  CPU/RSS/throughput measurements, and fault-injection accuracy/false-positive
  testing; it cannot be inferred from this synthetic generator.

The existing diagnosis is deliberately conservative: it abstains on overlapping
sibling spans, uncertain clock provenance or incomparable topologies rather
than claiming causal root-cause localization. Preserve those safeguards during
future throughput improvements.
