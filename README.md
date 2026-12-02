# orca-wsl2-benchmark

[![CI](https://github.com/zhang599su/orca-wsl2-benchmark/actions/workflows/ci.yml/badge.svg)](https://github.com/zhang599su/orca-wsl2-benchmark/actions/workflows/ci.yml)

**How much does WSL2's `/mnt/c` (9p filesystem) cost you when running ORCA — and how does that cost scale with MPI ranks?**

Short answer, measured on one benzene optimisation:

| ranks | project on `/mnt/c` | local ext4 scratch | penalty |
|---|---|---|---|
| 1 | 46.41 s | 34.22 s | **+35.6%** |
| 2 | 36.68 s | 22.50 s | **+63.0%** |
| 4 | 28.99 s | 16.49 s | **+75.8%** |

The penalty **grows with rank count**, which is the non-obvious part. See [Interpretation](#interpretation).

---

## Why this exists

If you run quantum chemistry in WSL2 with your project on the Windows drive (the default when you work from `C:\...`), every ORCA job writes its `.gbw`, `.densities`, `.tmp` and scratch files across the 9p protocol. You feel it as "WSL is slow", but the usual advice — "add more cores" — makes the *relative* loss worse, not better.

This repo measures it instead of guessing.

---

## Setup

| Item | Value |
|---|---|
| CPU | Intel i9-14900HX (24 cores / 32 threads) |
| OS | Windows 11 + WSL2 (Ubuntu), WSL memory cap 24 GB |
| ORCA | 6.1.1, `linux_x86-64_shared_openmpi418` |
| MPI | ORCA bundled OpenMPI 4.1.8 |
| Molecule | benzene, 12 atoms |
| Method | `B3LYP def2-SVP Opt TightSCF`, `%maxcore 1500` |
| Repeats | 1 per configuration (see [Limitations](#limitations)) |

Two locations, same input, same binary, same `maxcore`:

- **tree** — working directory inside the project tree on `/mnt/c` (9p)
- **scratch** — working directory on a local ext4 path (`/tmp`)

Only the working directory changes between the two. Nothing else.

---

## Results

Raw data: [`results/benchmark.csv`](results/benchmark.csv)

| ranks | tree wall (s) | scratch wall (s) | 9p penalty | scratch speedup | scratch efficiency |
|---|---|---|---|---|---|
| 1 | 46.41 | 34.22 | +35.6% | 1.00× | — |
| 2 | 36.68 | 22.50 | +63.0% | 1.52× | 76% |
| 4 | 28.99 | 16.49 | +75.8% | 2.07× | 52% |

Same table for the tree location, for comparison:

| ranks | tree speedup | tree efficiency |
|---|---|---|
| 1 | 1.00× | — |
| 2 | 1.27× | 63% |
| 4 | 1.60× | 40% |

`efficiency = speedup / ranks`. Below ~50%, adding ranks is not paying for itself.

---

## Interpretation

The absolute overhead is roughly **constant**:

| ranks | tree − scratch |
|---|---|
| 1 | 12.19 s |
| 2 | 14.18 s |
| 4 | 12.50 s |

Mean ≈ **13 s**, with no trend against rank count.

That is the whole point: the 9p overhead behaves like a **fixed I/O cost that does not parallelise**. Adding ranks shortens the compute part but leaves the ~13 s of filesystem work untouched, so:

- at 1 rank, 13 s out of 34 s is a 36% tax;
- at 4 ranks, 13 s out of 16 s is a 76% tax.

This also explains why the tree row stops scaling usefully: **4 ranks on `/mnt/c` (28.99 s) is still slower than 2 ranks on ext4 (22.50 s)** — you burn twice the cores and arrive later.

**Practical consequence:** if you must keep the project on `/mnt/c`, do not chase core count — move the working directory to ext4 first. Counted in core-seconds, the comparison is lopsided: 1 rank on ext4 costs 34 core-s, while 4 ranks on `/mnt/c` costs 116 core-s to finish 5 s sooner.

Recommended configuration that follows from the data: **2 ranks × N concurrent jobs**, working directory on ext4. Two ranks still buys 1.52× for 2× the cores (76% efficiency); four ranks only buys 2.07× for 4× the cores (52%), and the per-rank return collapses on 9p.

---

## Limitations

Written down on purpose — these are the reasons not to over-generalise the numbers.

1. **One molecule, one repeat.** Benzene is small (12 atoms, ~16–46 s per run). The absolute overhead is likely *larger* for bigger systems, so the penalty percentages here may be optimistic.
2. **No Windows-native comparison yet.** The Windows build of ORCA was not benchmarked, so this compares 9p vs ext4 *inside WSL2*, not WSL2 vs Windows.
3. **One machine.** Laptop CPU, laptop SSD, WSL2 with a 24 GB memory cap. Desktop hardware may behave differently.
4. **`wall_seconds` includes process startup.** It is what you actually wait for, but it is not a pure compute measurement; `orca_run_seconds` (parsed from `TOTAL RUN TIME`) is also recorded in the CSV for that reason.
5. **Penalty percentages are single-run.** No error bars. Treat ±few % as noise; the *trend* against rank count is the finding, not the third significant figure.

---

## Reproduce

```bash
# requires an ORCA install; set the binary path
export ORCA_BIN=/path/to/orca

# both locations, ranks 1/2/4
python bench/bench_orca.py --input inputs/M010.inp --ranks 1 2 4

# ext4 only, 2 repeats, median reported
python bench/bench_orca.py --input inputs/M010.inp --where scratch --repeat 2

# dry run: print what would execute
python bench/bench_orca.py --input inputs/M010.inp --dry-run
```

Outputs `results/benchmark.csv` and prints the summary table with filesystem deltas.

To produce the "tree" arm, run the script with the project checked out on a Windows-mounted path (i.e. `/mnt/c/...`). To produce the "scratch" arm, run it with a local ext4 working directory (`--scratch-dir`, defaults to a `mktemp` dir under `/tmp`).

No ORCA licence? The pipeline itself is still testable:

```bash
chmod +x tests/stub_orca
python tests/smoke_test.py          # launches the stub, asserts parsing + CSV
python tests/check_committed_csv.py # validates the published numbers
```

Windows-native arm (optional, untested here):

```powershell
.\bench\bench_orca_windows.ps1 -Ranks 1,2,4 -Repeat 2 -Orca "C:\ORCA\orca.exe"
```

Shut WSL down (`wsl --shutdown`) before the Windows arm so it is not competing for memory/CPU.

---

## Repo layout

```
bench/bench_orca.py              # WSL2 arm: ranks × filesystem
bench/bench_orca_windows.ps1     # Windows arm: ranks only
inputs/M010.inp                  # the exact input used (M010 = benzene)
results/benchmark.csv            # raw measurements
tests/stub_orca                  # fake ORCA, for CI without a licence
tests/smoke_test.py              # end-to-end test against the stub
tests/check_committed_csv.py     # guards the published numbers
.github/workflows/ci.yml         # runs the three above on every push
```

---

## TODO

- [ ] Repeat with a larger molecule (20–40 atoms) to see whether absolute overhead scales with system size
- [ ] Windows-native comparison (the `.ps1` exists, has not been run)
- [ ] 3 repeats per cell, report median ± range
- [ ] Test whether ORCA's `%maxcore` changes the picture

---

## License

MIT — see [LICENSE](LICENSE).
