# Dataset validation — 2027-01-02

Dataset snapshot: `program-reduction-dataset` commit `fbecb56` (35 entries).
Validation was run on CPUs 17,18,20,21,22,23 only (active experiment containers were on CPUs 2,4,5,6,7,8,9,11,13). The scheduler and experiment data were not touched.

## 1. Full rejection matrix (35 x 35)

- Cells: 1,225 = 35 diagonal + 1,190 off-diagonal pairs
- Diagonal: **35/35 `preserved`**
- Off-diagonal: **1,190/1,190 rejected** (`invalid_or_early_exit`, rc 1)
- Cross-accepted (`preserved`): **0**
- Timeouts / infrastructure failures: **0**
- Method: for each `(oracle_i, candidate_j)` pair, prepare `oracle_i/input`, replace `oracle_i`'s primary file with `candidate_j`'s primary file, and run the current embedded oracle inside the entry image on one idle CPU. Historical primary paths were recovered from snapshot `a846997`; `rust-167829` uses `input/seed/src/route/router_scheme.rs`.
- Harness note: C/C++ entries require `--security-opt seccomp=unconfined` (the canonical driver uses this; an earlier harness run without it produced false early exits and was rerun).
- Artifact: `rejection_matrix_35x35.csv`.

## 2. Multi-file joint-reduction directory overlay baseline

- Scope: **21** current entries with `input.reduction_targets` length > 1 (19 in the old snapshot)
- Method: copy entry `input/` tree with fresh mtimes to a temporary candidate directory and pass that directory to `predict.sh`
- Result: **21/21 `preserved`**, exit 0
- Artifact: `overlay_baseline.csv`.

## 3. Oracle timing / stability

- Scope: all 35 entries, 3 repeats each = 105 runs
- Result: **105/105 `preserved`**, exit 0
- Sum of per-entry means: **269.91 s**
- Mean per entry: **7.71 s**
- Slowest per-entry means:
  - `ecj-5567` 27.96 s
  - `checkerframework-1838` 25.35 s
  - `checkerframework-6566` 25.19 s
  - `ecj-177` 23.84 s
  - `javac-8319461` 21.19 s
  - `checkerframework-6430` 20.34 s
  - `checkerframework-691` 16.91 s
  - `kotlin-13555` 16.32 s
- Timing runs used `PREDICT_CPUS=1`, `PREDICT_MEMORY=4g`, pinned to one idle CPU per worker; entries were run in parallel on six idle CPUs. Runs that failed under parallel load or local state were retried sequentially (see notes).
- Artifact: `timing_repeats.csv`.

## Post-validation fixes and re-checks

1. **`--pids-limit 128` fix applied**: all dataset entry drivers and the dataset `docker/pool.sh` now use `--pids-limit 512`; tools templates/checks/generator defaults were updated to 512. Canonical `predict.sh` reruns on one idle CPU: `gcc-111059` preserved in 1.79 s, `checkerframework-689` preserved in 3.64 s, `checkerframework-691` preserved in 12.82 s.
2. **Stale `gcc-111059/.docker-pool.state` removed** (backed up outside the dataset worktree); canonical `gcc-111059` now works without `PREDICT_POOL_STATE=/dev/null`.
3. **`ecj-177` load timeout raised from 35 s to 90 s**: rechecked with six parallel canonical runs on CPUs 17,18,20,21,22,23; **6/6 preserved** (13.46–35.27 s).
4. **Healthy controls**: `javac-8280873` threshold depth 2 is above a 300-overload JDK8 control with max depth 1; `checkerframework-6566` threshold 2,000 is above a CF 3.43.0 healthy control with 0 line-505 hits.

Remaining note: timing values in this report were collected before the `--pids-limit` and `ecj-177` timeout fixes; they remain valid per-run observations but post-fix timing should be re-collected when a fresh full timing baseline is requested.
