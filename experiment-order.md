# Experiment execution order for program-reduction entries

Ordering for running reduction experiments over the 36 verified entries: fastest / cheapest first.

## Scoring and measurement

- `seed_time_s`: wall-clock time of one `./predict.sh` seed run, measured sequentially on the host during the final smoke (2026-12-29).
- `tokens`: `cl100k_base` tokens of the entry's authoritative `input.reduction_targets` source files; byte-identical copies are counted once.
- `score_k`: `seed_time_s * tokens / 1000` (k token-seconds). Rationale: reduction oracle calls scale roughly with the token size of the program being reduced, so total experiment cost is roughly proportional to `oracle_time * token_count`. Ascending score gives the fastest/cheapest-first order; ties are broken by `seed_time_s` then `tokens`.
- This is an execution-order heuristic, not a hard runtime guarantee; entries with many targets have extra filesystem work per candidate, and all timings can vary with host load.

## Phases

- **P1 (ranks 1-12)**: quick pilot/calibration. 12 entries, 7.78 s seed total, 157,155 tokens, score sum 76.6k. Run these first to validate the experiment harness and measure actual oracle calls per token.
- **P2 (ranks 13-25)**: standard batch. 13 entries, 25.78 s seed total, 1,599,281 tokens, score sum 997.6k.
- **P3 (ranks 26-33)**: heavy batch. 8 entries, 41.26 s seed total, 2,318,883 tokens, score sum 3,537.2k. Run after P1/P2; budget extra wall clock for `checkerframework-6430`, `clang-140584`, `javac-8319461`, `clang-55798`.
- **P4 (ranks 34-36)**: very heavy tail. 3 entries, 28.10 s seed total, 940,995 tokens, score sum 4,704.4k. Run separately with per-entry checkpoints; start with `clang-55798`, then `checkerframework-6566`, then `ecj-5567`.

## Ranked entries

| rank | phase | entry | targets | seed_time_s | tokens | score_k |
|---:|:---:|---|---:|---:|---:|---:|
| 1 | P1 | `rust-159519` | 1 | 0.37 | 1438 | 0.5 |
| 2 | P1 | `gcc-72845` | 1 | 0.17 | 4626 | 0.8 |
| 3 | P1 | `gcc-111059` | 1 | 0.15 | 5776 | 0.9 |
| 4 | P1 | `rust-160242` | 1 | 0.24 | 6407 | 1.5 |
| 5 | P1 | `javac-8242022` | 1 | 1.41 | 2746 | 3.9 |
| 6 | P1 | `rust-164141` | 4 | 0.69 | 7189 | 5.0 |
| 7 | P1 | `gcc-69459` | 1 | 0.42 | 15029 | 6.3 |
| 8 | P1 | `go-76950` | 1 | 0.36 | 19194 | 6.9 |
| 9 | P1 | `gcc-98753` | 1 | 0.76 | 11664 | 8.9 |
| 10 | P1 | `checkerframework-689` | 1 | 1.57 | 6430 | 10.1 |
| 11 | P1 | `ecj-177` | 1 | 1.34 | 8515 | 11.4 |
| 12 | P1 | `clang-25650` | 1 | 0.30 | 68141 | 20.4 |
| 13 | P2 | `rust-162109` | 3 | 4.56 | 5318 | 24.3 |
| 14 | P2 | `rust-166712` | 19 | 0.27 | 94692 | 25.6 |
| 15 | P2 | `checkerframework-1838` | 1 | 6.78 | 5280 | 35.8 |
| 16 | P2 | `kotlin-71369` | 1 | 2.53 | 17426 | 44.1 |
| 17 | P2 | `rust-162124` | 3 | 2.46 | 18356 | 45.2 |
| 18 | P2 | `rust-159116` | 41 | 0.29 | 194085 | 56.3 |
| 19 | P2 | `rust-72837` | 1 | 2.00 | 28151 | 56.3 |
| 20 | P2 | `rust-159894` | 33 | 0.50 | 156499 | 78.2 |
| 21 | P2 | `rust-161913` | 77 | 1.04 | 80145 | 83.4 |
| 22 | P2 | `javac-8280873` | 32 | 1.56 | 55854 | 87.1 |
| 23 | P2 | `clang-23086` | 95 | 0.31 | 434756 | 134.8 |
| 24 | P2 | `go-59432` | 9 | 0.31 | 449633 | 139.4 |
| 25 | P2 | `rust-151088` | 11 | 3.17 | 59086 | 187.3 |
| 26 | P3 | `kotlin-13555` | 59 | 6.44 | 45360 | 292.1 |
| 27 | P3 | `clang-59152` | 6 | 5.22 | 63735 | 332.7 |
| 28 | P3 | `checkerframework-691` | 1 | 6.96 | 50065 | 348.5 |
| 29 | P3 | `rust-166566` | 60 | 0.53 | 853684 | 452.5 |
| 30 | P3 | `rust-162245` | 312 | 4.20 | 115177 | 483.7 |
| 31 | P3 | `checkerframework-6430` | 69 | 11.34 | 47004 | 533.0 |
| 32 | P3 | `clang-140584` | 20 | 0.51 | 1051716 | 536.4 |
| 33 | P3 | `javac-8319461` | 221 | 6.06 | 92142 | 558.4 |
| 34 | P4 | `clang-55798` | 17 | 4.83 | 136531 | 659.4 |
| 35 | P4 | `checkerframework-6566` | 86 | 19.81 | 77156 | 1528.5 |
| 36 | P4 | `ecj-5567` | 101 | 3.46 | 727308 | 2516.5 |

**Totals**: 36 entries, 102.92 s seed time, 5,016,314 cl100k_base tokens (deduplicated over byte-identical target copies).

## Execution rules for the next experiment runner

1. Execute in rank order; finish P1 before P2, and so on. Record a checkpoint per entry so a long batch can resume.
2. Before an experiment batch, re-run the per-entry seed smoke on changed entries; regenerate this order if any oracle or target file changed.
3. Keep the entry oracle semantics unchanged. The single-call cost is already near the real compiler floor for slow entries (e.g. CF 4.5 good compilation, two kotlinc/javac+ecj runs).
4. For parallel runs, the per-container limits are 2 CPUs / 2 GB (`PREDICT_CPUS=2`, `PREDICT_MEMORY=2g`). Do not exceed the host/runner concurrency budget; for P3/P4 prefer sequential or low concurrency to avoid inflating timings.
5. Treat `score_k` as the primary order; if the reducer records actual cost per entry, update the score with measured oracle-call count × `seed_time_s` for the next campaign.
