#!/bin/bash

# Parallel-scheduled oracle for rust-63791.
#
# The checks are the upstream Perses oracle of this bug
# (benchmark/rust-63791/r.sh); only the scheduling changes: the independent stages run concurrently.
# Each stage runs in its own temporary directory, because the upstream stages
# share the names of the files they produce.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
#!/usr/bin/env bash

# Longest per-process wall cap in this script is 60s (enforced by `timeout`);
# set the CPU limit to 2x=120s so real runs finish, but a process that outlives
# `timeout` (e.g. a compiler grandchild orphaned when its driver was SIGKILLed) is
# reaped by the kernel via RLIMIT_CPU, which `timeout` cannot reach across reparenting.
# The value below is in CPU seconds (ulimit -t sets RLIMIT_CPU).
ulimit -t 120

set -o nounset
set -o pipefail

readonly FILE="mutant.rs"

readonly RUSTC_VERSION="1.34.0"
readonly CORRECT_RUSTC_VERSION="1.33.0"
rustup toolchain install "${RUSTC_VERSION}"
rustup toolchain install "${CORRECT_RUSTC_VERSION}"

readonly EXTRA_FLAGS="-C opt-level=3"

readonly EXE_WRONG="./wrong.out"
if ! timeout -s 9 60 rustup run "${RUSTC_VERSION}" rustc -C target-cpu=haswell ${EXTRA_FLAGS} -o "${EXE_WRONG}" "${FILE}"; then
  exit 1
fi

readonly EXE_CORRECT="./correct.out"
if ! timeout -s 9 60 rustup run "${RUSTC_VERSION}" rustc -C target-cpu=ivybridge ${EXTRA_FLAGS} -o "${EXE_CORRECT}" "${FILE}"; then
  exit 1
fi

readonly EXE_CORRECT_2="./correct_2.out"
if ! timeout -s 9 60 rustup run "${CORRECT_RUSTC_VERSION}" rustc -C target-cpu=haswell ${EXTRA_FLAGS} -o "${EXE_CORRECT_2}" "${FILE}"; then
  exit 1
fi

readonly EXE_WRONG="./wrong.out"
readonly EXE_CORRECT="./correct.out"
readonly EXE_CORRECT_2="./correct_2.out"

readonly OUTPUT_WRONG="wrong_output.txt"
readonly OUTPUT_CORRECT_1="correct_output.txt"
readonly OUTPUT_CORRECT_2="correct_output_2.txt"

# ------------------------------------------------------------------------------
# Scheduler
# ------------------------------------------------------------------------------
# Every concurrent stage runs in its own directory, because the upstream stages
# share the names of the files they produce.
WORK_DIR=$(pwd)
FILE_ABS="$WORK_DIR/$FILE"

CLEANUP_DIRS=()
cleanup() {
    for dir in "${CLEANUP_DIRS[@]}"; do
        rm -rf "$dir"
    done
}
trap cleanup EXIT

# launch <label> <function> [args...] -- run the function in its own temporary
# directory, concurrently with the other launched jobs
launch() {
    local label=$1
    shift
    local tmp_dir
    tmp_dir=$(mktemp -d "/tmp/parallel_r_${label}.XXXXXX")
    CLEANUP_DIRS+=("$tmp_dir")
    LAST_DIR="$tmp_dir"
    (
        cp "$FILE_ABS" "$tmp_dir/" || exit 1
        cd "$tmp_dir" || exit 1
        "$@"
    ) &
    LAST_PID=$!
}

# wait_all <pid>... -- wait for all jobs; if any of them failed, kill the rest
# and exit 1 (the same verdict as the serial upstream script)
wait_all() {
    local pids=("$@")
    local count=${#pids[@]}
    local status=0
    while [ $count -gt 0 ]; do
        wait -n
        status=$?
        if [ $status -ne 0 ]; then
            kill "${pids[@]}" 2>/dev/null
            exit 1
        fi
        count=$((count - 1))
    done
}

# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# The buggy compiler must build the program, and the program must crash.
check_wrong() {
    if ! timeout -s 9 60 rustup run "${RUSTC_VERSION}" rustc -C target-cpu=haswell ${EXTRA_FLAGS} -o "${EXE_WRONG}" "${FILE}"; then
        return 1
    fi
    if (timeout -s 9 30 "${EXE_WRONG}") &> "${OUTPUT_WRONG}"; then
        return 1
    fi
    return 0
}

# The same compiler with another target must build the program, and the
# program must run.
check_correct() {
    if ! timeout -s 9 60 rustup run "${RUSTC_VERSION}" rustc -C target-cpu=ivybridge ${EXTRA_FLAGS} -o "${EXE_CORRECT}" "${FILE}"; then
        return 1
    fi
    if ! timeout -s 9 30 "${EXE_CORRECT}" &> "${OUTPUT_CORRECT_1}"; then
        return 1
    fi
    return 0
}

# The other compiler must build the program, and the program must run.
check_correct_2() {
    if ! timeout -s 9 60 rustup run "${CORRECT_RUSTC_VERSION}" rustc -C target-cpu=haswell ${EXTRA_FLAGS} -o "${EXE_CORRECT_2}" "${FILE}"; then
        return 1
    fi
    if ! timeout -s 9 30 "${EXE_CORRECT_2}" &> "${OUTPUT_CORRECT_2}"; then
        return 1
    fi
    return 0
}

# ------------------------------------------------------------------------------
# Phase 1: the three builds, which do not depend on each other
# ------------------------------------------------------------------------------
launch wrong check_wrong; pid_wrong=$LAST_PID; dir_wrong=$LAST_DIR
launch correct check_correct; pid_correct=$LAST_PID; dir_correct=$LAST_DIR
launch correct_2 check_correct_2; pid_correct_2=$LAST_PID; dir_correct_2=$LAST_DIR

wait_all "$pid_wrong" "$pid_correct" "$pid_correct_2"

# ------------------------------------------------------------------------------
# Phase 2: the two correct builds must produce the same output, and the
# buggy build must produce a different one
# ------------------------------------------------------------------------------
if ! diff -q "${dir_correct}/${OUTPUT_CORRECT_1}" "${dir_correct_2}/${OUTPUT_CORRECT_2}" > /dev/null; then
    exit 1
fi

if diff -q "${dir_wrong}/${OUTPUT_WRONG}" "${dir_correct}/${OUTPUT_CORRECT_1}" > /dev/null; then
    exit 1
fi

exit 0
