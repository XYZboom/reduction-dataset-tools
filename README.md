# Tools for the program-reduction dataset.

These helpers operate on the dataset repository (`~/Code/program-reduction-dataset`
by default, override with `DATASET_ROOT`); they are not part of the dataset
itself and live here so the dataset repository stays data-only.

`docs/ORACLE-EXECUTION-MODELS.md` holds the measured numbers for the oracle
execution models (per-stage timings, per-candidate cost of each model,
concurrency throughput, the equivalence recipe, and the pitfalls that were
hit). It describes how the **tools** behave, not what the dataset contains.

| Tool | Purpose |
|---|---|
| `import_target.py` | Import an upstream benchmark target into the dataset |
| `extract_trajectory.py` | Extract a labelled candidate trajectory from a recorded reduction run |
| `update_entry.py` | Refresh an entry's metadata (hashes, oracle variants, trajectory) |
| `validate_dataset.py` | Check sha256 integrity and the dataset entry contract |
| `build_manifest.py` | Rebuild `datasets/manifest.json` |
| `check_oracle_equivalence.py` | Prove an oracle variant agrees with the canonical one on real candidates |
| `check_native_equivalence.py` | Compare docker vs native execution (documents why native was rejected) |
| `export_toolchain.sh` | Export the oracle toolchain out of the docker image |
| `measure_stage_timings.sh` | Per-stage wall clock of the canonical oracle |
| `measure_throughput.sh` | Throughput vs `PREDICT_JOBS` |
| `measure_execution_models.sh` | docker-run vs container-pool vs native, per candidate |
| `compare_execution_modes.sh` | Throughput and verdict agreement of the two docker modes |
| `sweep_throughput.sh` | mode x cpus x jobs sweep |
| `measure_daemon_cost.sh` | dockerd cost: container creation vs exec attach |

## Environment

```bash
export DATASET_ROOT=~/Code/program-reduction-dataset
export CAND_DIR=/tmp/traj/candidates        # candidate programs for the measurement scripts
```

`CAND_DIR` is produced by `extract_trajectory.py`:

```bash
python3 extract_trajectory.py \
    --run ~/Code/SemaShrink/reproductions/clang-22382-cdd-veto-20261212-233000/arm-t4-baseline \
    --out /tmp/traj
```
