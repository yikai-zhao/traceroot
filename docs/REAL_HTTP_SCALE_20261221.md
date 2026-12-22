# Real HTTP scale and delay localization campaign

Run from a clean checkout with Python 3.12 on Linux. No third-party dependencies, external traffic or paid resources. Each shard creates eight independently listening localhost HTTP/1.1 handlers inside one asyncio process, with persistent real TCP connections; every completed root request must have eight measured handler spans. All timestamps share a host monotonic clock. No claim of cross-host clocks, production deployments, parallel fan-out or real incident localization.

```sh
for i in 0 1 2 3; do
  python experiments/http_chain.py --requests 250001 --workers 32 --out run/shard$i &
done
wait
PYTHONPATH=src python experiments/analyze_scale.py run/shard0 run/shard1 run/analysis01.json
PYTHONPATH=src python experiments/analyze_scale.py run/shard2 run/shard3 run/analysis23.json
PYTHONPATH=src python experiments/fault_campaign.py --out run/fault
PYTHONPATH=src python -m unittest discover -s tests -q
```

Measured four-shard results: **1,000,004 successful root HTTP requests, 8,000,032 real handler invocations/spans, zero root failures**. Per-shard 3,013–3,080 root requests/s, p99 18.98–19.76 ms and peak RSS 32.75–32.95 MiB. Per-shard throughput is not summed into a cluster benchmark. Exact disk-backed comparison of all four files (two separate pairs) confirmed hashes and 8,000,032 spans; 59,015–59,470 spans/sec per pair, 32.875 MiB peak process RSS. Both comparisons returned no threshold regression. SQLite disk footprint is not RSS.

Separate randomized controlled delay campaign: 1,000 injected 50 ms delay episodes and 250 controls, 3 baseline and 3 candidate root requests per episode (7,500 root requests, 60,000 spans). Legacy and disk-backed analyzers agree on all 1,250 episodes. Correct localization 1,000/1,000, false alarms 0/250; inclusive-time ranking baseline 130/1,000 (same regression detector). These are repeated request-level episodes, not independent host or production incidents; all eight service stages can be selected, but only one injected delay type is tested. Results should not be generalized to arbitrary root causes. TraceRoot attributes measured contributors, not causal proof.

Evidence: per-shard reports, comparison reports, campaign labels/predictions, sample raw spans and SHA-256 manifest under evidence/http-scale-20261221. Full raw traces and latencies are large; regenerate via the commands above. A manifest identifies the exact measured files, not byte-identical future timings.

Streaming comparison accepts contiguous trace groups with arbitrary group order, up to 4,096 spans per group and 16 KiB per line; SQLite enforces global evidence and trace-ID uniqueness and exact medians. It rejects incomparable topology, clock provenance and overlapping siblings via the original span analyzer. It does not implement arbitrary interleaving, cross-host synchronization or the non-span incident event analyzer; it omits unbounded evidence-ID lists from the output. Use `python -m traceroot --stream-compare BASELINE CANDIDATE`.
