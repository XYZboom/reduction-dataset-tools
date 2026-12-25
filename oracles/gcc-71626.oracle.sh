#!/bin/bash

# Parallel-scheduled oracle for gcc-71626.
# Upstream source: benchmark/gcc-71626/r.sh
# This bug has no reference build and no sanity stage: the GOODCC and
# BADCC compile stages are independent, so they run concurrently.
# The independent compile stages are scheduled concurrently, and a bug-specific
# diagnostic signature is enforced in addition to the upstream generic checks
# (the WHICH / GOODCOMP switches are kept).

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
ulimit -t 60
WHICH=0    # 0: gcc; 1: clang
GOODCOMP=1 # 0: doesn't compile; 1: compiles
BADCC=("gcc-4.9.0 -O3")
GOODCC=("gcc")
CFILE=small.c
TIMEOUTCC=30
set -o pipefail
set -o nounset

# upstream: rm -f out*.txt
rm -f out*.txt

# --- scheduler ---------------------------------------------------------------
CLEANUP_DIRS=()
LAST_DIR=""
cleanup() {
    for dir in "${CLEANUP_DIRS[@]}"; do
        rm -rf "$dir"
    done
}
trap cleanup EXIT

WORK_DIR=$(pwd)
CFILE_ABS="$WORK_DIR/$CFILE"

# launch <label> <function> [args...] -- runs the function in its own
# temporary directory, concurrently with the other launched jobs
launch() {
    local label=$1
    shift
    local tmp_dir
    tmp_dir=$(mktemp -d "/tmp/parallel_r_$label.XXXXXX")
    CLEANUP_DIRS+=("$tmp_dir")
    (
        cp "$CFILE_ABS" "$tmp_dir/"
        cd "$tmp_dir" || exit 1
        # the upstream script lets a few diagnostics reach stdout; the caller
        # only looks at the exit code, so they are sent to stderr here
        "$@" >&2
    ) &
    LAST_PID=$!
    LAST_DIR="$tmp_dir"
}

# wait_all <pid>... -- waits for all jobs; if any of them failed, kill the
# rest and exit 1 (same verdict as the serial upstream script)
wait_all() {
    local pids=("$@")
    local count=${#pids[@]}
    while [ $count -gt 0 ]; do
        wait -n
        local status=$?
        if [ $status -ne 0 ]; then
            kill "${pids[@]}" 2>/dev/null
            exit 1
        fi
        ((count--))
    done
}

# --- check functions: the upstream commands, unchanged ---
check_good_cc() {
    cc="$1"
      rm -f ./t ./out1.txt
    
      (timeout -s 9 $TIMEOUTCC $cc $CFILE > out1.txt 2>&1) >&/dev/null
      ret=$?
    
      if [ $GOODCOMP -eq 1 ]; then # does compile
        if [ $ret -ne 0 ]; then
          exit 1
        fi
      else # does not compile, so make sure it doesn't ICE
        if grep 'internal compiler error: ' out1.txt \
          || grep 'PLEASE ATTACH THE FOLLOWING FILES TO THE BUG REPORT' out1.txt; then
          exit 1
        fi
      fi
}

check_bad_cc() {
    cc="$1"
      rm -f ./t ./out2.txt
    
      (timeout -s 9 $TIMEOUTCC $cc $CFILE > out2.txt 2>&1) >&/dev/null
    
      if [ $WHICH -eq 1 ]; then # clang
        if ! grep 'PLEASE ATTACH THE FOLLOWING FILES TO THE BUG REPORT' out2.txt \
          || ! grep 'The annotation should be until the most recent cached token' out2.txt \
          || grep ':[0-9]*: error: ' out2.txt | grep -E -v 'error: expected'; then #conflicting|error: declaration|error: variable'
          exit 1
        fi
      else # gcc
        if ! grep -F 'internal compiler error: in output_constant_pool_2, at varasm.c:3816' out2.txt; then
          exit 1
        fi
      fi
}

# --- orchestration ---
# Phase 1: the GOODCC and BADCC stages do not depend on each other
pids=()
launch good_cc_gcc check_good_cc "gcc"
pids+=($LAST_PID)
launch bad_cc_gcc-4.9.0--O3 check_bad_cc "gcc-4.9.0 -O3"
pids+=($LAST_PID)
wait_all "${pids[@]}"

exit 0
