#!/usr/bin/env python3
"""Deterministic, bounded-memory synthetic scale benchmark for TraceRoot.

This is a *generator/parser throughput* test, NOT an actual HTTP load test and
NOT evidence of diagnosis accuracy. Records counts and hashes for reproducibility.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import platform
import time
import tracemalloc


def generate(path: Path, requests: int, spans_per_request: int, services: int) -> dict:
    if not (1 <= requests <= 10_000_000 and 2 <= spans_per_request <= 32):
        raise ValueError("requests must be 1..10M and spans per request 2..32")
    if not (2 <= services <= spans_per_request ):
        raise ValueError("invalid services")
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    start = time.perf_counter()
    rows = 0
    bytes_written = 0
    with path.open("wb", buffering=1024 * 1024) as out:
        for request_index in range(requests):
            trace_id = f"scale-{request_index:09d}"
            base_ns = request_index * 1_000_000_000
            # Serial chain, all child spans strictly contained by parent.
            for span_index in range(spans_per_request):
                start_ns = base_ns + span_index * 100_000
                duration_ns = (2 * spans_per_request - span_index) * 100_000
                fields = {"trace_id": trace_id, "span_id": f"s{span_index}",
                          "parent_span_id": f"s{span_index - 1}" if span_index else None,
                          "service": f"svc-{span_index % services}", "operation": "GET /scale",
                          "clock_domain": "local_monotonic", "clock_host_id": "synthetic-host",
                          "duration_ms": duration_ns / 1_000_000}
                if fields["parent_span_id"] is None:
                    del fields["parent_span_id"]
                obj = {"id": f"{trace_id}-s{span_index}", "time_ns": start_ns,
                       "kind": "service_span", "source": "synthetic_benchmark",
                       "fields": fields}
                line = (json.dumps(obj, separators=(",", ":"), sort_keys=True) + "\\n").encode()
                out.write(line)
                digest.update(line)
                bytes_written += len(line)
                rows += 1
    elapsed = time.perf_counter() - start
    return {"synthetic_requests": requests, "synthetic_spans": rows,
            "spans_per_request": spans_per_request, "distinct_services": services,
            "bytes": bytes_written, "sha256": digest.hexdigest(),
            "generation_seconds": round(elapsed, 4),
            "generated_spans_per_second": round(rows / max(elapsed, 1e-9), 2)}


def validate_stream(path: Path, *, expected_spans: int, spans_per_request: int, services: int) -> dict:
    """Streaming JSON/schema/integrity audit with constant working set.

    Does not claim to run the full attribution algorithm.
    """
    started = time.perf_counter()
    digest = hashlib.sha256()
    counts = 0
    last_trace = -1
    last_span = -1
    tracemalloc.start()
    try:
        with path.open("rb", buffering=1024 * 1024) as stream:
            for line in stream:
                digest.update(line)
                obj = json.loads(line)
                if obj["kind"] != "service_span":
                    raise ValueError("expected service_span only")
                fields = obj["fields"]
                trace_num = int(fields["trace_id"].split("-")[-1])
                span_num = int(fields["span_id"][1:])
                if trace_num < last_trace or (trace_num == last_trace and span_num != last_span + 1):
                    raise ValueError("records not in expected sequential order")
                if trace_num > last_trace and last_trace >= 0 and last_span != spans_per_request - 1:
                    raise ValueError("previous trace ended early")
                if trace_num > last_trace and span_num != 0:
                    raise ValueError("trace must start with root")
                if span_num >= spans_per_request:
                    raise ValueError("span index exceeds configured shape")
                if trace_num > last_trace + 1:
                    raise ValueError("missing trace")
                if fields["service"] != f"svc-{span_num % services}":
                    raise ValueError("unexpected service label")
                expected_parent = f"s{span_num - 1}" if span_num else None
                if fields.get("parent_span_id") != expected_parent:
                    raise ValueError("invalid span parent")
                if obj["time_ns"] < 0 or fields["duration_ms"] < 0:
                    raise ValueError("invalid time")
                last_trace, last_span = trace_num, span_num
                counts += 1
        if counts and last_span != spans_per_request - 1:
            raise ValueError("final trace ended early")
        if counts != expected_spans:
            raise ValueError(f"expected {expected_spans} spans, got {counts}")
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    elapsed = time.perf_counter() - started
    return {"validated_spans": counts, "sha256": digest.hexdigest(),
            "validation_seconds": round(elapsed, 4),
            "validated_spans_per_second": round(counts / max(elapsed, 1e-9), 2),
            "tracemalloc_peak_bytes": peak}


def run(output: Path, *, requests: int, spans_per_request: int, services: int) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    data_path = output / "synthetic-spans.jsonl"
    generation = generate(data_path, requests, spans_per_request, services)
    validation = validate_stream(data_path, expected_spans=generation["synthetic_spans"],
                                 spans_per_request=spans_per_request, services=services)
    if generation["sha256"] != validation["sha256"]:
        raise RuntimeError("SHA-256 mismatch")
    result = {"benchmark_type": "synthetic_streaming_scale_only",
              "status": "PASS", "generation": generation, "validation": validation,
              "environment": {"python": platform.python_version(), "platform": platform.platform()},
              "limits": ["Generated traces, not HTTP requests or independent real network traffic.",
                         "Validates streaming parsing, ordering and SHA-256, not diagnostic accuracy.",
                         "tracemalloc excludes file cache and some native allocations.",
                         "Single-host sequential-chain shape, not distributed fan-out.",
                         "Full analyzer still has its independent 8 MB input limit."]}
    (output / "report.json").write_text(json.dumps(result, indent=2) + "\\n")
    return result


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--requests", type=int, default=1000)
    p.add_argument("--spans-per-request", type=int, default=5)
    p.add_argument("--services", type=int, default=5)
    p.add_argument("--output", type=Path, default=Path("lab-output/synthetic-scale"))
    args = p.parse_args()
    print(json.dumps(run(args.output, requests=args.requests,
                         spans_per_request=args.spans_per_request,
                         services=args.services), indent=2))


if __name__ == "__main__":
    main()
