# Dataset validation — 2026-12-29

Dataset snapshot: `program-reduction-dataset` commit `a846997` (historical 36-entry snapshot); this report is the 35-entry projection after removing the later-deleted runtime-regression entry.

## 1. Full rejection matrix (35 x 35, later-deleted entry removed)

- Oracle runs: 1,190 off-diagonal pairs (`oracle_i` on `primary` of entry `j`, i != j)
- Result: **1,190/1,190 rejected** (`invalid_or_early_exit`, exit 1)
- Cross-accepted (`preserved`): **0**
- Infrastructure errors / timeouts: **0**
- Diagonal: 35/35 self baseline runs are `preserved` (from the 3-repeat baseline below)
- Combined matrix: 1,225 cells = 35 preserved diagonal + 1,190 rejected off-diagonal

Artifact: `rejection_matrix_35x35.csv`.

## 2. Multi-file joint-reduction directory overlay baseline

- Scope: 19 entries with `input.reduction_targets` length > 1 ("一起缩减" entries)
- Method: copy entry `input/` tree to a temporary candidate directory and pass that directory to `predict.sh`
- Result: **19/19 `preserved`**, exit 0
- Finding: `rust-72837` initially failed (`invalid_or_early_exit`) because directory overlay preserved the old source mtime with `cp -p`, so Cargo reused the cached target and skipped rustc. Fixed by copying without preserving mtime in dataset commit `a846997`; rerun passes (`preserved`, 4.343 s).

Artifact: `overlay_baseline.csv`.

## 3. Oracle timing / stability

- Scope: all 35 entries, 3 sequential repeats each = 105 baseline runs
- Result: **105/105 `preserved`**, exit 0
- Sequential sum of per-entry mean: 246.50 s
- Mean per entry: 7.04 s
- Slowest per-entry means: checkerframework-6430 28.08 s, checkerframework-6566 24.37 s, rust-162245 18.47 s, rust-166712 14.47 s, clang-55798 13.34 s

Artifact: `timing_repeats.csv`.

## Future work

Expanding the dataset (adding new entries to cover the full 8-compiler x 7-class x 3 = 168-slot matrix, especially accept-invalid, non-Rust exec-crash, and missing compiler/class cells) is explicitly future work. Experiments in this snapshot use the 35-entry projection after removing the later-deleted entry and report its actual coverage rather than claiming a balanced 168-slot matrix.
