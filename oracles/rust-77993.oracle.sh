#!/bin/bash

# Parallel-scheduled oracle for rust-77993.
#
# The checks are the upstream Perses oracle of this bug
# (benchmark/rust-77993/r.sh); only the scheduling changes: the independent stages run concurrently.
# Each stage runs in its own temporary directory, because the upstream stages
# share the names of the files they produce.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
readonly FILE="mutant.rs"

#!/usr/bin/env bash

# Longest per-process wall cap in this script is 30s (enforced by `timeout`);
# set the CPU limit to 2x=60s so real runs finish, but a process that outlives
# `timeout` (e.g. a compiler grandchild orphaned when its driver was SIGKILLed) is
# reaped by the kernel via RLIMIT_CPU, which `timeout` cannot reach across reparenting.
# The value below is in CPU seconds (ulimit -t sets RLIMIT_CPU).
ulimit -t 60
set -o nounset
set -o pipefail

readonly OUTPUT="temp_compilation_output.tmp.txt"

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

# The program must be syntactically correct.
check_parse() {
    if ! timeout -s 9 30 rustc -Z parse-only mutant.rs; then
        return 1
    fi
    return 0
}

# The compilation must fail with the internal compiler error of the bug.
check_compile() {
    if timeout -s 9 30 rustc --crate-type=staticlib -C debuginfo=2 -C opt-level=z -C target-cpu=skylake mutant.rs &> "${OUTPUT}"; then
        return 1
    fi
if ! grep --quiet --fixed-strings "error: internal compiler error: compiler/rustc_middle/src/ty/sty.rs:2150:18: tuple_fields called on non-tuple" "${OUTPUT}"; then
    return 1
fi
if ! grep --quiet --fixed-strings "thread 'rustc' panicked at 'Box<Any>', compiler/rustc_errors/src/lib.rs:945:9" "${OUTPUT}"; then
    return 1
fi
if ! grep --quiet --fixed-strings "note: the compiler unexpectedly panicked. this is a bug." "${OUTPUT}"; then
    return 1
fi
    return 0
}

# ------------------------------------------------------------------------------
# The two checks do not depend on each other
# ------------------------------------------------------------------------------
launch parse check_parse; pid_parse=$LAST_PID
launch compile check_compile; pid_compile=$LAST_PID

wait_all "$pid_parse" "$pid_compile"

exit 0
