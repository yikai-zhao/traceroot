# Release validation — 2026-12-21

Local Linux, Python 3.12, g++ 12-compatible C++17.

`PYTHONPATH=src:. python -m unittest discover -s tests -q`

**81 tests passed.**

All six entries in the multiprocess source/evidence/archive manifest matched SHA-256. The per-episode assignments, ground truth and predictions are included.

No paid infrastructure or remote CI was started. Test results are local, not an independent third-party certification.
