import json
from pathlib import Path
import tempfile
import unittest
from traceroot.core import read_events
from traceroot.traces import compare_runs
from traceroot.streaming import compare_streams

class StreamingTests(unittest.TestCase):
    def test_parity(self):
        paths=[Path('fixtures/regression')/n for n in ('baseline.jsonl','db_slow.jsonl')]
        old=compare_runs(*(read_events(p)[0] for p in paths))
        new=compare_streams(*paths)
        for k in ('decision','contributors','baseline_median_wall_ms','candidate_median_wall_ms'):
            self.assertEqual(old[k], new[k])
        self.assertEqual(old['hypothesis']['service'],new['hypothesis']['service'])
    def test_duplicate(self):
        p=Path('fixtures/regression/baseline.jsonl')
        with tempfile.TemporaryDirectory() as d:
            q=Path(d)/'dup';q.write_bytes(p.read_bytes()+p.read_bytes())
            with self.assertRaises(ValueError): compare_streams(p,q)
