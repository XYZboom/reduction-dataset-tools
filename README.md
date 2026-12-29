# Tools for the program-reduction dataset.

These helpers operate on the dataset repository, which they reach through the
`DATASET_ROOT` environment variable; they are not part of the dataset itself
and live here so the dataset repository stays data-only.

The dataset these tools operate on is
[`program-reduction-dataset`](https://github.com/XYZboom/program-reduction-dataset),
and the upstream oracle scripts they compare against are in
[`perses`](https://github.com/XYZboom/perses).

```bash
git clone https://github.com/XYZboom/reduction-dataset-tools.git
cd reduction-dataset-tools
export DATASET_ROOT=/path/to/program-reduction-dataset
```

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
| `generate_entries.py` | Regenerate every entry from the upstream benchmark (seed, parallel oracle, metadata, image recipe) |
| `check_entries.py` | Every entry must reproduce its own defect through its own `predict.sh` |
| `check_equivalence.py` | The parallel oracle must decide exactly like the upstream oracle on the seed and on mutations of it |
| `check_reproduction.py` | The upstream oracle on the seed, inside the oracle image |
| `scripts/gen_rust_xml_oracles.py` | The parallel oracles of the Rust and XML families, from their upstream scripts |
| `scripts/gen_rust_xml_entries.py` | The Rust and XML entries (seed, predict.sh, metadata, image recipe) |
| `scripts/check-upstream.sh` | The upstream Rust and XML oracles on their seeds, inside the toolchain images |
| `scripts/check-parallel.sh` | Several predict.sh processes of one entry judge at the same time |

## Directory layout

```
templates/predict.sh.tmpl        the entry script: driver + embedded oracle
templates/docker-up.sh.tmpl      the container-pool helper of an entry
templates/docker-down.sh.tmpl    the container-pool helper of an entry
templates/oracle-parallel.skel.md  how a parallel oracle is written
oracles/<entry-id>.oracle.sh     the parallel oracle of one entry
schemas/                         the entry schema (build-time artefact)
scripts/                         build-time helper scripts
docs/                            design notes and measured numbers
```

## Producing an entry

The oracle of an entry is **derived from the upstream oracle of that bug
(Perses benchmark unless overridden in `entry_sources.json`) with its
independent compile stages scheduled concurrently**. Entries with an
observable compiler diagnostic additionally enforce a **bug-specific diagnostic
signature** (`oracles/signatures.json`); the upstream script remains the base.
The model implementation is the upstream `benchmark/gcc-59903-parallel/r.sh`;
the rules are in `templates/oracle-parallel.skel.md`.

```bash
# 1. write the parallel oracle of the entry
#    -> oracles/<entry-id>.oracle.sh  (see templates/oracle-parallel.skel.md)
# 2. regenerate the entry (seed program, predict.sh, metadata, image recipe)
python3 generate_entries.py \
    --family-images clang=program-reduction/toolchain-clang:latest,gcc=program-reduction/toolchain-gcc:latest
# 3. refresh the hashes
python3 update_entry.py --entry <entry-id>
# 4. the three gates
python3 check_equivalence.py --entry <entry-id>   # seed/mutation regression vs upstream
python3 check_entries.py --entry <entry-id>        # the entry reproduces its defect
python3 validate_dataset.py                       # hashes and entry contract
```

Never hand-edit an entry in the dataset repository: change the oracle or the
templates here, then regenerate.

### The Rust and XML families

The Rust and XML oracles are generated from their upstream scripts, because
all the entries of a family share one shape:

```bash
# the parallel oracles of both families
python3 scripts/gen_rust_xml_oracles.py
# the entries themselves
python3 scripts/gen_rust_xml_entries.py --family rust
python3 scripts/gen_rust_xml_entries.py --family xml
```

The families differ from the C ones in three places, and the tools follow
each of them: the seed file has another name (`mutant.rs`, `input.xml`), the
upstream directory is elsewhere (`benchmark/xml/<entry-id>` for the XML ones),
and the XML oracles read `$XML_JAR_DIR` from the environment of the container.

## Multi-file entries

An entry whose seed is a project rather than one source file keeps the whole
project under `input/`.  `metadata.json` lists every input file, the files
subject to reduction, and the dependency/support files.  There is no primary
field: `input.reduction_targets` is authoritative:

```json
"input": {
  "directory": "input",
  "files": ["input/seed/main.go", "input/seed/go.mod", "input/seed/p/p.go"],
  "reduction_targets": ["input/seed/main.go", "input/seed/p/p.go"],
  "source_dependency_files": ["input/seed/go.mod"],
  "sha256": { "...": "..." }
}
```

`predict.sh` copies the complete `input/` tree into the container work
directory for every candidate.  A single-file candidate is accepted only when
`reduction_targets` has exactly one entry and replaces that file.  Joint
multi-target entries have no primary and require a candidate directory
overlaying the input tree.  With no arguments `predict.sh` runs the complete
seed input tree.

`scripts/gen_unknown_loc_entries.py` accepts the `seed_files` list already used
by some `verification.json` files.  When `verification.json` declares
`reduction_targets`, their existing language source files are preserved as
joint targets; non-source build/config/data files stay dependencies. Otherwise
all language source files are the reduction targets.  Paths are preserved relative to `verify/<candidate>/`.

## Environment

```bash
export DATASET_ROOT=/path/to/program-reduction-dataset
export UPSTREAM_BENCHMARK=/path/to/perses/benchmark   # upstream oracle scripts
export CAND_DIR=/tmp/traj/candidates        # candidate programs for the measurement scripts
```

`DATASET_ROOT` is the checkout of the dataset repository, `UPSTREAM_BENCHMARK`
the `benchmark/` directory of the upstream Perses repository. The seed/mutation
regression check compares an entry against its upstream oracle and needs the
latter.

`CAND_DIR` is produced by `extract_trajectory.py`:

```bash
python3 extract_trajectory.py \
    --run /path/to/a/recorded-reduction-run \
    --out /tmp/traj
```
