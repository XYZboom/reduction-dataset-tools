# Validation — fixed instruction-budget protections (2027-01-02, post-change)

Dataset snapshot: `program-reduction-dataset` commit `d816e6c` (35 entries).
Validation used idle CPUs `0,1,3,5`; checks ran with `--security-opt seccomp=unconfined` so the in-container instruction counter could call `perf_event_open`. Active experiment containers were pinned to other CPUs.

## What changed

- Every `predict.sh` now embeds a Perl guard (`insguard.pl`) inside `run_oracle()` and runs the oracle under a fixed **retired-user-instruction budget** (`perf_event_open(PERF_COUNT_HW_INSTRUCTIONS)`), replacing wall-clock protection timeouts.
- Budget per entry = **3 × measured seed instruction count** (minimum `gcc-111059`: 588,828,996; maximum `javac-8319461`: 510,915,557,430).
- Bug verdict logic (JDI recursion depth, breakpoint/line-hit counts, ICE strings, output comparison, good-compiler checks) is unchanged.
- `ecj-5567`, `ecj-177`, `javac-8280873`: JDI attach synchronization now waits for a deterministic verbose-class-load milestone instead of a wall-clock sleep/gate.
- All 35 drivers pass `--security-opt seccomp=unconfined` to Docker; `validate_dataset.py` reports all 35 entries valid.
- `metadata.json` `files["predict.sh"]` hashes updated; legacy `oracle.canonical_sha256` values were left unchanged.

## 1. Full rejection matrix (35 × 35)

- Cells: **1,225** = 35 diagonal + 1,190 off-diagonal
- Diagonal: **35/35 `preserved`** (`rc=0`)
- Off-diagonal: **1,190/1,190 rejected** (`invalid_or_early_exit`, `rc=1`)
- Cross-accepted: **0**
- Timeouts / infrastructure failures: **0**
- Run time: **675.4 s** with 4 workers; slowest cell `kotlin-13555 ← clang-25650` at 33.1 s.

Method: prepare `oracle_i/input`, replace oracle_i's historical primary file with candidate_j's primary file, run the current embedded oracle in the entry image on one idle CPU; historical primary paths recovered from snapshot `a846997`; `rust-167829` uses `input/seed/src/route/router_scheme.rs`.

Artifacts: `~/.hermes/cache/scratch/validate_20270102/out_insguard/rejection_matrix_35x35.{jsonl,csv}`.
