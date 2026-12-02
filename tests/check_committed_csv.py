#!/usr/bin/env python3
"""Validate the committed results/benchmark.csv.

Guards against the published numbers drifting away from the schema, and against
someone committing a hand-edited CSV that no longer matches the columns the
benchmark script emits.
"""

from __future__ import annotations

import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(ROOT, "results", "benchmark.csv")

EXPECTED_COLUMNS = [
    "molecule_id", "ranks", "location", "run",
    "wall_seconds", "orca_run_seconds", "peak_memory_mb", "status", "workdir",
]
EXPECTED_LOCATIONS = {"tree", "scratch"}
EXPECTED_RANKS = {1, 2, 4}


def fail(message: str) -> None:
    print(f"[FAIL] {message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    if not os.path.isfile(CSV_PATH):
        fail(f"missing {CSV_PATH}")

    with open(CSV_PATH, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != EXPECTED_COLUMNS:
            fail(f"unexpected columns: {reader.fieldnames}")
        rows = list(reader)

    if len(rows) != 6:
        fail(f"expected 6 alternating rows (3 ranks x 2 locations), got {len(rows)}")

    locations = {r["location"] for r in rows}
    ranks = {int(r["ranks"]) for r in rows}
    if locations != EXPECTED_LOCATIONS:
        fail(f"expected locations {EXPECTED_LOCATIONS}, got {locations}")
    if ranks != EXPECTED_RANKS:
        fail(f"expected ranks {EXPECTED_RANKS}, got {ranks}")

    for row in rows:
        if row["status"] != "ok":
            fail(f"non-ok row committed: {row}")
        if float(row["wall_seconds"]) <= 0:
            fail(f"non-positive wall time: {row}")
        if not row["molecule_id"]:
            fail(f"empty molecule id: {row}")

    print(f"[OK] results/benchmark.csv valid: {len(rows)} rows, "
          f"ranks {sorted(ranks)}, locations {sorted(locations)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
