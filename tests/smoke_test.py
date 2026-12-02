#!/usr/bin/env python3
"""End-to-end smoke test: run the benchmark against a stub ORCA binary.

No real ORCA installation is required. ``tests/stub_orca`` writes an output
file containing the two lines the benchmark parses, so this exercises the full
path: input rewriting -> subprocess launch -> output parsing -> CSV writing ->
summary printing.

Exit code 0 means the pipeline works; any assertion failure is non-zero.

Run locally with:
    python tests/smoke_test.py
"""

from __future__ import annotations

import csv
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUB = os.path.join(ROOT, "tests", "stub_orca")
INPUT = os.path.join(ROOT, "inputs", "M010.inp")
BENCH = os.path.join(ROOT, "bench", "bench_orca.py")

EXPECTED_COLUMNS = [
    "molecule_id", "ranks", "location", "run",
    "wall_seconds", "orca_run_seconds", "peak_memory_mb", "status", "workdir",
]


def fail(message: str) -> None:
    print(f"[FAIL] {message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    if not os.path.isfile(STUB):
        fail(f"stub binary missing: {STUB}")
    if not os.access(STUB, os.X_OK):
        fail("stub binary is not executable (run: chmod +x tests/stub_orca)")

    with tempfile.TemporaryDirectory() as tmp:
        out_csv = os.path.join(tmp, "smoke.csv")
        cmd = [
            sys.executable, BENCH,
            "--orca", STUB,
            "--input", INPUT,
            "--ranks", "1", "2",
            "--where", "scratch",
            "--repeat", "1",
            "--scratch-dir", os.path.join(tmp, "scratch"),
            "--out", out_csv,
            "--timeout", "120",
        ]
        print("$ " + " ".join(cmd))
        proc = subprocess.run(cmd, cwd=ROOT, check=False, capture_output=True, text=True)
        sys.stdout.write(proc.stdout)
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr)
            fail(f"benchmark exited with {proc.returncode}")

        if not os.path.isfile(out_csv):
            fail("benchmark did not write the CSV")

        with open(out_csv, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != EXPECTED_COLUMNS:
                fail(f"unexpected columns: {reader.fieldnames}")
            rows = list(reader)

        if len(rows) != 2:
            fail(f"expected 2 rows (ranks 1 and 2), got {len(rows)}")

        seen_ranks = set()
        for row in rows:
            seen_ranks.add(int(row["ranks"]))
            if row["status"] != "ok":
                fail(f"row marked not-ok: {row}")
            wall = float(row["wall_seconds"])
            if wall <= 0:
                fail(f"wall_seconds not positive: {wall}")
            orca = float(row["orca_run_seconds"])
            # The writer rounds to 2 decimals, so the stub reports 500 msec
            # rather than an awkward value: 0.5 is exact in binary floating
            # point and survives rounding unchanged.
            if abs(orca - 0.5) > 1e-9:
                fail(f"TOTAL RUN TIME not parsed correctly: {orca}")
            if abs(float(row["peak_memory_mb"]) - 22.5) > 1e-6:
                fail(f"peak memory not parsed correctly: {row['peak_memory_mb']}")
            if row["molecule_id"] != "M010":
                fail(f"molecule id wrong: {row['molecule_id']}")

        if seen_ranks != {1, 2}:
            fail(f"rank sweep wrong: {seen_ranks}")

    print("\n[OK] smoke test passed: 2 rows, status ok, runtime and memory parsed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
