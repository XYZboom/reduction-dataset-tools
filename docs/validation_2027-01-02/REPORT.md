# Dataset validation — 2027-01-02 (post-fix fresh run)

Dataset snapshot: `program-reduction-dataset` with all fixes (35 entries).
Validation used idle CPUs 18,19,20,21,22,23; active experiment containers were on CPUs 2,4,5,6,7,8,9,11,13,14 and were not touched. Scheduler was not restarted.

## 1. Full rejection matrix (35 x 35)

- Cells: 1,225 = 35 diagonal + 1,190 off-diagonal pairs
- Diagonal: **35/35 `preserved`**
- Off-diagonal: **1,190/1,190 rejected** (`invalid_or_early_exit`, rc 1)
- Cross-accepted (`preserved`): **0**
- Timeouts / infrastructure failures: **0**
- Method: for each `(oracle_i, candidate_j)` pair, prepare `oracle_i/input`, replace `oracle_i`'s historical primary file with `candidate_j`'s primary file, and run the current embedded oracle in the entry image on one idle CPU. Historical primary paths were recovered from snapshot `a846997`; `rust-167829` uses `input/seed/src/route/router_scheme.rs`.
- Initial post-fix run exposed 2 cross-accepts for `ecj-177` (`ecj-5567` and `javac-8242022`) after the deadline increase; `ecj-177` was tightened to a bug-specific **JDI recursion depth >= 8** on `isProperType` and its whole 35-candidate row was rerun cleanly.

## 2. Multi-file joint-reduction directory overlay baseline

- Scope: **21** entries with `input.reduction_targets` length > 1
- Method: copy entry `input/` tree to a temporary candidate directory (fresh mtimes) and pass that directory to `predict.sh`
- Result: **21/21 `preserved`**

## 3. Oracle timing / stability

- Scope: all 35 entries, 3 repeats each = 105 runs
- Result: **105/105 `preserved`**, exit 0
- Sum of per-entry means: **258.16 s**
- Mean per entry: **7.38 s**
- Slowest per-entry means:
  - `checkerframework-1838` 33.71 s
  - `checkerframework-6430` 26.29 s
  - `checkerframework-6566` 23.25 s
  - `javac-8319461` 22.45 s
  - `checkerframework-691` 19.10 s
  - `ecj-5567` 17.98 s
  - `kotlin-13555` 17.53 s
  - `rust-162245` 10.88 s
- Timing runs used `PREDICT_CPUS=1`, `PREDICT_MEMORY=4g`, pinned to one idle CPU per worker; entries were run in parallel on six idle CPUs.

## Fixes reflected in this run

1. **`--pids-limit`**: all dataset drivers and `docker/pool.sh` now use 512; tools templates/checks/generator defaults updated to 512. Canonical reruns of `checkerframework-689`, `checkerframework-691`, `gcc-111059` all preserve.
2. **Stale `gcc-111059/.docker-pool.state`** removed (backed up outside the dataset worktree).
3. **`ecj-177` oracle made bug-specific**: replaced total-hit count (`isProperType` hits > 2,000) with JDI recursion **depth >= 8** on `ParameterizedTypeBinding:isProperType` / `TypeVariableBinding:isProperType`. Calibration:
   - Original seed: max depth 29-32, marker in ~1.3 s; healthy good ECJ 3.36.0 depth 0;
   - `ecj-5567` and `javac-8242022` candidates: do not reach depth 8 and are rejected;
   - marker deadline 15 s; good ECJ 3.36.0 starts only after marker; good-time gate 2.887 s;
   - 3/3 repeats preserved (3.68-7.43 s); 6/6 parallel runs preserved (5.79-5.80 s).
4. **Healthy controls**:
   - `javac-8280873` threshold depth 2 > JDK8 healthy control max depth 1;
   - `checkerframework-6566` threshold 2,000 > CF 3.43.0 healthy control 0 line-505 hits.
