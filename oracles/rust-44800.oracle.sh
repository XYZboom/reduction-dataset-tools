#!/bin/bash

# Parallel-scheduled oracle for rust-44800.
#
# The checks are the upstream Perses oracle of this bug
# (benchmark/rust-44800/r.sh); only the scheduling changes: the independent stages run concurrently.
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

readonly FILE="mutant.rs"

readonly BUGGY_RUSTC_VERSION="1.20.0"
readonly CORRECT_RUSTC_VERSION="1.47.0"
readonly CORRECT_RUSTC_VERSION_2="1.47.0"
rustup toolchain install "${BUGGY_RUSTC_VERSION}" --force
rustup toolchain install "${CORRECT_RUSTC_VERSION}" --force
rustup toolchain install "${CORRECT_RUSTC_VERSION_2}" --force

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

# The buggy compiler must build the program, and the program must misbehave
# under valgrind.
check_wrong() {
    if ! timeout -s 9 60 rustup run "${BUGGY_RUSTC_VERSION}" rustc -o "${EXE_WRONG}" "${FILE}"; then
        return 1
    fi
    if (timeout -s 9 30 valgrind "${EXE_WRONG}") &> "${OUTPUT_WRONG}"; then
        return 1
    fi
    return 0
}

# The correct compiler must build the program, and the program must be clean
# under valgrind.
check_correct() {
    if ! timeout -s 9 60 rustup run "${CORRECT_RUSTC_VERSION}" rustc -o "${EXE_CORRECT}" "${FILE}"; then
        return 1
    fi
    if ! timeout -s 9 30 valgrind "${EXE_CORRECT}"; then
        return 1
    fi
    timeout -s 9 30 "${EXE_CORRECT}" &> "${OUTPUT_CORRECT_1}"
    return 0
}

# The second correct compiler must build the program, and the program must be
# clean under valgrind.
check_correct_2() {
    if ! timeout -s 9 60 rustup run "${CORRECT_RUSTC_VERSION_2}" rustc -o "${EXE_CORRECT_2}" "${FILE}"; then
        return 1
    fi
    if ! timeout -s 9 30 valgrind "${EXE_CORRECT_2}"; then
        return 1
    fi
    timeout -s 9 30 "${EXE_CORRECT_2}" &> "${OUTPUT_CORRECT_2}"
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
# Phase 2: the two correct builds must produce the same output
# ------------------------------------------------------------------------------
if ! diff -q "${dir_correct}/${OUTPUT_CORRECT_1}" "${dir_correct_2}/${OUTPUT_CORRECT_2}" > /dev/null; then
    exit 1
fi

exit 0
