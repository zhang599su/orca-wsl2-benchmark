#!/usr/bin/env python3
"""Benchmark ORCA across MPI rank counts and working-directory locations.

Answers two questions with numbers instead of folklore:

1. ``ranks`` - wall time at 1/2/4/... MPI ranks for one input, so you can see
   where parallel efficiency collapses.
2. ``where`` - the same job run with its working directory on a Windows-mounted
   path (``/mnt/c``, 9p) versus a local ext4 path. Any difference is pure
   filesystem overhead, not chemistry.

Every run uses the same input keywords, the same ``%maxcore`` and the same
molecule, so rank counts and locations are directly comparable.

Usage
-----
    export ORCA_BIN=/opt/orca/orca
    python bench/bench_orca.py --input inputs/benzene-opt.inp --ranks 1 2 4
    python bench/bench_orca.py --input inputs/benzene-opt.inp --where scratch --repeat 2
    python bench/bench_orca.py --input inputs/benzene-opt.inp --dry-run

Standard library only. Tested on WSL2 (Ubuntu) with ORCA 6.1.1.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

COLUMNS = [
    "molecule_id",
    "ranks",
    "location",
    "run",
    "wall_seconds",
    "orca_run_seconds",
    "peak_memory_mb",
    "status",
    "workdir",
]


def rewrite_nprocs(text: str, nprocs: int) -> str:
    """Set ``nprocs`` inside the ``%pal`` block, leaving everything else alone."""
    return re.sub(r"(?mi)^(\s*nprocs\s+)\d+", rf"\g<1>{nprocs}", text)


def rewrite_maxcore(text: str, maxcore: int) -> str:
    return re.sub(r"(?mi)^(%maxcore\s+)\d+", rf"\g<1>{maxcore}", text)


def parse_orca_runtime(text: str) -> float | None:
    """Seconds from ORCA's ``TOTAL RUN TIME:`` line."""
    match = re.search(
        r"TOTAL RUN TIME:\s*(\d+)\s*days\s*(\d+)\s*hours\s*(\d+)\s*minutes\s*(\d+)\s*seconds\s*(\d+)\s*msec",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    days, hours, minutes, seconds, msec = (int(g) for g in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds + msec / 1000.0


def parse_peak_memory(text: str) -> float | None:
    for pattern in (
        r"Maximum memory used throughout the entire run:\s*([\d.]+)\s*MB",
        r"Maximum memory used[^\n]*?([\d.]+)\s*MB",
        r"peak memory[^\n]*?([\d.]+)\s*MB",
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1))
    return None


def run_job(orca_bin, base_inp, mid, ranks, location, maxcore, timeout, run_index,
            workroot, keep_root, login_shell):
    if location == "scratch":
        root = os.path.join(workroot, f"{mid}_np{ranks}_r{run_index}")
    else:
        root = os.path.join(keep_root, f"{mid}_np{ranks}_r{run_index}")
    if os.path.isdir(root):
        shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)

    text = rewrite_maxcore(rewrite_nprocs(base_inp, ranks), maxcore)
    inp_name = f"{mid}.inp"
    with open(os.path.join(root, inp_name), "w", encoding="utf-8") as fh:
        fh.write(text)

    if login_shell:
        cmd = ["bash", "-lc", f"exec {orca_bin} {inp_name}"]
    else:
        cmd = [orca_bin, inp_name]

    out_path = os.path.join(root, f"{mid}.out")
    started = time.time()
    timed_out = False
    rc = 0
    try:
        proc = subprocess.run(
            cmd, cwd=root, check=False,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout,
        )
        rc = proc.returncode
        captured = proc.stdout
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        captured = exc.stdout or b""
        rc = -1
    elapsed = time.time() - started

    if not os.path.isfile(out_path) and captured:
        # ORCA sometimes writes only to stdout; promote it so parsing works.
        with open(out_path, "wb") as fh:
            fh.write(captured)

    output = ""
    if os.path.isfile(out_path):
        with open(out_path, "r", encoding="utf-8", errors="replace") as fh:
            output = fh.read()

    ok = "terminated normally" in output.lower()
    return {
        "molecule_id": mid,
        "ranks": ranks,
        "location": location,
        "run": run_index,
        "wall_seconds": round(elapsed, 2),
        "orca_run_seconds": round(parse_orca_runtime(output) or 0.0, 2),
        "peak_memory_mb": parse_peak_memory(output) or "",
        "status": "ok" if ok else ("timeout" if timed_out else f"failed(rc={rc})"),
        "workdir": root,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark ORCA rank scaling and filesystem overhead.")
    parser.add_argument("--orca", default=os.environ.get("ORCA_BIN"),
                        help="path to the ORCA binary (default: $ORCA_BIN)")
    parser.add_argument("--input", required=True, help="ORCA .inp file to use as the base")
    parser.add_argument("--ranks", nargs="+", type=int, default=[1, 2, 4])
    parser.add_argument("--where", nargs="+", choices=["tree", "scratch"], default=["tree", "scratch"],
                        help="'tree' = working dir next to this repo; 'scratch' = local temp dir")
    parser.add_argument("--tree-dir", default="runs", help="working root for the 'tree' arm")
    parser.add_argument("--scratch-dir", default=None, help="working root for the 'scratch' arm (default: mktemp)")
    parser.add_argument("--repeat", type=int, default=1, help="runs per configuration")
    parser.add_argument("--maxcore", type=int, default=1500, help="%%maxcore value to write into each input")
    parser.add_argument("--timeout", type=int, default=3600, help="per-run timeout in seconds")
    parser.add_argument("--out", default=os.path.join("results", "benchmark.csv"))
    parser.add_argument("--no-login-shell", action="store_true",
                        help="run ORCA directly instead of wrapping in 'bash -lc'")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.dry_run and not args.orca:
        print("[fatal] no ORCA binary: pass --orca or set ORCA_BIN", file=sys.stderr)
        return 2
    if not os.path.isfile(args.input):
        print(f"[fatal] input not found: {args.input}", file=sys.stderr)
        return 2

    with open(args.input, "r", encoding="utf-8") as fh:
        base_inp = fh.read()
    mid = os.path.splitext(os.path.basename(args.input))[0]

    keep_root = os.path.abspath(args.tree_dir)
    if "tree" in args.where:
        os.makedirs(keep_root, exist_ok=True)
    workroot = args.scratch_dir or tempfile.mkdtemp(prefix="orca_bench_")

    print(f"ORCA     : {args.orca}")
    print(f"input    : {args.input}  (id={mid})")
    print(f"matrix   : ranks {args.ranks} x locations {args.where} x {args.repeat} run(s)")
    print(f"tree     : {keep_root}")
    print(f"scratch  : {workroot}\n")

    rows = []
    for location in args.where:
        for ranks in args.ranks:
            for run_index in range(1, args.repeat + 1):
                label = f"{mid} np={ranks} {location}"
                if args.dry_run:
                    print(f"[dry-run] {label}")
                    continue
                print(f"running {label} (run {run_index}/{args.repeat}) ...", flush=True)
                row = run_job(args.orca, base_inp, mid, ranks, location, args.maxcore,
                              args.timeout, run_index, workroot, keep_root,
                              not args.no_login_shell)
                print(f"          {row['status']}  wall={row['wall_seconds']}s  "
                      f"orca={row['orca_run_seconds']}s  mem={row['peak_memory_mb']} MB")
                rows.append(row)

    if args.dry_run or not rows:
        return 0

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    grouped = {}
    for row in rows:
        grouped.setdefault((row["location"], row["ranks"]), []).append(row["wall_seconds"])

    print("\n" + "=" * 66)
    print(f"{'location':9s} {'ranks':>5s} {'wall(s)':>9s} {'speedup':>8s} {'efficiency':>11s}")
    print("-" * 66)
    for location in args.where:
        baseline = None
        for ranks in sorted(args.ranks):
            values = grouped.get((location, ranks))
            if not values:
                continue
            wall = statistics.median(values)
            if baseline is None:
                baseline = wall
            speedup = baseline / wall if wall else 0.0
            print(f"{location:9s} {ranks:5d} {wall:9.2f} {speedup:8.2f} {speedup / ranks * 100:10.0f}%")
        print("-" * 66)

    tree = {r: statistics.median(v) for (loc, r), v in grouped.items() if loc == "tree"}
    scratch = {r: statistics.median(v) for (loc, r), v in grouped.items() if loc == "scratch"}
    for ranks in sorted(set(tree) & set(scratch)):
        delta = (tree[ranks] - scratch[ranks]) / scratch[ranks] * 100
        verdict = "slower" if delta > 1 else ("faster" if delta < -1 else "same")
        print(f"  filesystem at {ranks} rank(s): tree is {delta:+.1f}% vs local scratch ({verdict})")

    print(f"\nwritten -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
