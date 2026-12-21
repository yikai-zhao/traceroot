"""Bounded-memory scale benchmark smoke tests.

These do not claim HTTP traffic or end-to-end diagnostic accuracy.
"""
import importlib.util
from pathlib import Path
import tempfile
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "scale_trace_benchmark.py"
spec = importlib.util.spec_from_file_location("scale_trace_benchmark", MODULE_PATH)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


class ScaleBenchmarkTests(unittest.TestCase):
    def test_small_stream_has_valid_shape_and_matching_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = benchmark.run(Path(tmp), requests=13, spans_per_request=5, services=4)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["generation"]["synthetic_requests"], 13)
            self.assertEqual(report["generation"]["synthetic_spans"], 65)
            self.assertEqual(report["validation"]["validated_spans"], 65)
            self.assertEqual(report["generation"]["sha256"], report["validation"]["sha256"])

    def test_rejects_partial_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "spans.jsonl"
            benchmark.generate(path, 4, 5, 3)
            lines = path.read_bytes().splitlines(keepends=True)
            path.write_bytes(b"".join(lines[:-1]))
            with self.assertRaises(ValueError):
                benchmark.validate_stream(path, expected_spans=19,
                                          spans_per_request=5, services=3)

    def test_rejects_tampered_parent(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "spans.jsonl"
            benchmark.generate(path, 2, 3, 2)
            lines = path.read_text().splitlines()
            row = json.loads(lines[1])
            row["fields"]["parent_span_id"] = "nonexistent"
            lines[1] = json.dumps(row)
            path.write_text("\n".join(lines) + "\n")
            with self.assertRaisesRegex(ValueError, "span parent"):
                benchmark.validate_stream(path, expected_spans=6,
                                          spans_per_request=3, services=2)

    def test_dimension_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                benchmark.generate(Path(tmp) / "out.jsonl", 0, 5, 5)
            with self.assertRaises(ValueError):
                benchmark.generate(Path(tmp) / "out.jsonl", 10, 4, 5)


if __name__ == "__main__":
    unittest.main()
