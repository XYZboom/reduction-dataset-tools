# Canonical parallel oracle — skeleton and rules

Every dataset entry carries an oracle that answers one question about a
candidate program:

    exit 0   the candidate still reproduces the defect (interesting)
    exit 1   the candidate does not reproduce the defect (rejected)

The oracle runs **inside the container**, in a directory that contains the
candidate as `small.c`.  It must be the upstream Perses oracle of that bug
(`benchmark/<bug-id>/r.sh`) with its **independent compile stages scheduled
concurrently**.  The checks and their meaning must not change; only the
scheduling changes.

## Model implementation

`benchmark/gcc-59903-parallel/r.sh` (in the Perses fork) is the upstream model
for "the same checks, scheduled concurrently".  Read it before writing one:

    /home/xyzboom/Code/perses-semashrink/benchmark/gcc-59903-parallel/r.sh

## Required structure

```bash
#!/bin/bash

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
# (ulimit, BADCC*/GOODCC*/MODE/TIMEOUT*/CFILE/CFLAG/CLANGFC, ...)

# --- scheduler ---
CLEANUP_DIRS=()
cleanup() { for dir in "${CLEANUP_DIRS[@]}"; do rm -rf "$dir"; done; }
trap cleanup EXIT

# launch <label> <function> [args...]   -- runs the function in its own
# temporary directory, concurrently with the other launched jobs
launch() { ... }

# wait_all <pid>...  -- waits for all jobs; if any of them failed, kill the
# rest and exit 1 (same verdict as the serial upstream script)
wait_all() { ... }

# --- phase 1: the checks that do not depend on each other ---
#   (sanity compile of clang-7.1.0, sanity compile of gcc-7.1.0, the reference
#    build+run that produces out0.txt, a ccomp -interp stage if the upstream
#    script has one, ...)
# The reference output must be written to a directory the next phase knows.

# --- phase 2: the checks that need the reference output ---
#   (every GOODCC: compile, run, diff against the reference;
#    every BADCC list: the failure mode the upstream script expects)

exit 0
```

## Rules

1. **Same checks, same meaning.** Every command and every rejection condition
   of the upstream `r.sh` must appear.  Do not add checks, do not drop checks,
   do not change the expected failure mode (ICE vs. hang vs. wrong result vs.
   execution failure).
2. **Only the scheduling changes.**  Independent stages run concurrently.
   Stages that consume the reference output (`out0.txt`) must run after the
   reference stage finished.
3. **Each concurrent job gets its own directory** (`mktemp -d`), because the
   upstream stages share the names `t`, `out0.txt`, `out1.txt`, `out2.txt`.
4. **Verdict:** 0 if and only if every check passed, 1 otherwise.  When a job
   fails, kill the remaining jobs and exit 1.
5. **Keep the upstream timeouts** (`TIMEOUTCC`, `TIMEOUT`, `TIMEOUTEXE`,
   `TIMEOUTCCOMP`, `TIMEOUTCCBAD`, `BADTIMEOUT`, ...) and the upstream `ulimit`.
6. The oracle must not print anything on stdout that the caller needs; the
   caller only looks at the exit code.  Diagnostics go to stderr.

## Output file

Write the oracle to

    /home/xyzboom/Code/reduction-dataset-tools/oracles/<entry-id>.oracle.sh

The file is the **oracle half only** (everything above the `exit 0`), it is
embedded verbatim into the entry's `predict.sh` and executed as `r.sh` inside
the container.

## Self-check before you report

Run the oracle inside the oracle image and show the result:

```bash
cp /home/xyzboom/Code/perses-semashrink/benchmark/<entry-id>/small.c /tmp/<entry>-seed.c
cp /home/xyzboom/Code/perses-semashrink/benchmark/<entry-id>/r.sh     /tmp/<entry>-upstream.sh

mkdir -p /tmp/<entry>-check && cd /tmp/<entry>-check && cp /tmp/<entry>-seed.c small.c
docker run --rm --network none --cpus 2 --memory 4g \
  -v /tmp/<entry>-check:/results -w /results --entrypoint /bin/bash \
  program-reduction/oracle-base:perses \
  -c 'cd /results && bash /path/to/your/oracle.sh; echo "PARALLEL_EXIT=$?"'
# expect PARALLEL_EXIT=0

# and the upstream oracle on the same seed, for comparison
docker run --rm --network none --cpus 2 --memory 4g \
  -v /tmp/<entry>-check:/results -w /results --entrypoint /bin/bash \
  program-reduction/oracle-base:perses \
  -c 'cd /results && bash r.sh; echo "UPSTREAM_EXIT=$?"'
# expect UPSTREAM_EXIT=0
```

Report, per bug: the file you wrote, the two exit codes, and any deviation
from the upstream script you had to make (with the upstream line you quoted).
