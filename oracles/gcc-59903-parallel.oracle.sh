#!/bin/bash

# Parallel-scheduled oracle for gcc-59903-parallel.
#
# The upstream oracle of this benchmark entry is already the
# parallel rewrite (benchmark/gcc-59903-parallel/r.sh); the checks below
# are its checks, with the independent compile stages scheduled
# concurrently.  Every stage runs in its own temporary
# directory, because the upstream stages share the names t,
# out0.txt, out1.txt and out2.txt.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
ulimit -t 60
BADCC=("gcc-4.8.2 -m32 -O3")
GOODCC=("ccomp -fall")
TIMEOUTCC=10
TIMEOUT=30
CFILE=small.c
CFLAG="-o t"
CLANGFC="clang-7.1.0 -O0 -Wall -fwrapv -ftrapv -fsanitize=undefined,address"
# --- scheduler -------------------------------------------------------------
CLEANUP_DIRS=()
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
    tmp_dir=$(mktemp -d "/tmp/parallel_r_${label}.XXXXXX")
    CLEANUP_DIRS+=("$tmp_dir")
    LAST_DIR="$tmp_dir"
    (
        cp "$CFILE_ABS" "$tmp_dir/"
        cd "$tmp_dir" || exit 1
        "$@"
    ) &
    LAST_PID=$!
}

# wait_all <pid>... -- waits for all jobs; if any of them failed, kill the
# rest and exit 1 (same verdict as the serial upstream script)
wait_all() {
    local pids=("$@")
    local count=${#pids[@]}
    local status=0
    while [ $count -gt 0 ]; do
        wait -n
        status=$?
        if [ $status -ne 0 ]; then
            kill "${pids[@]}" 2>/dev/null
            wait "${pids[@]}" 2>/dev/null
            exit 1
        fi
        ((count--))
    done
    return 0
}

# Sanity check for Clang warnings
check_sanity_clang() {
    timeout -s 9 $TIMEOUTCC clang-7.1.0 -pedantic -Wall -Wsystem-headers -O0 -c $CFILE > out.txt 2>&1 \
        && ! grep -q -E 'conversions than data arguments|incompatible redeclaration|ordered comparison between pointer|eliding middle term|end of non-void function|invalid in C99|specifies type|should return a value|incompatible pointer to|incompatible integer to|type specifier missing' out.txt
}

# Sanity check for GCC warnings
check_sanity_gcc() {
    timeout -s 9 $TIMEOUTCC gcc-7.1.0 -Wall -Wextra -Wsystem-headers -O0 $CFILE > outa.txt 2>&1 \
        && ! grep -q -E 'division by zero|without a cast|control reaches end|return type defaults|cast from pointer to integer|useless type name in empty declaration|no semicolon at end|type defaults to|too few arguments for format|incompatible pointer|ordered comparison of pointer with integer|declaration does not declare anything|expects type|pointer from integer|incompatible implicit|excess elements in struct initializer|comparison between pointer and integer' outa.txt
}

# Reference generation (out0.txt)
check_reference() {
    timeout -s 9 $TIMEOUT $CLANGFC $CFLAG $CFILE >&/dev/null \
        && { timeout -s 9 $TIMEOUT ./t > out0.txt 2>&1 ; } >&/dev/null
}

# Good compiler check
check_good_cc() {
    local cc="$1"
    local ref_file="$2"

    if [[ $cc == ccomp* ]]; then
        timeout -s 9 $TIMEOUT $cc -interp $CFLAG $CFILE >&/dev/null || return 1
    fi

    timeout -s 9 $TIMEOUT $cc $CFLAG $CFILE >&/dev/null \
        && { timeout -s 9 $TIMEOUT ./t > out1.txt 2>&1 ; } >&/dev/null \
        && diff -q "$ref_file" out1.txt > /dev/null
}

# Bad compiler check (ICE)
check_bad_cc() {
    local cc="$1"
    timeout -s 9 $TIMEOUT $cc $CFLAG $CFILE > out.txt 2>&1
    grep 'internal compiler error' out.txt > /dev/null
}

# --- phase 1: the checks that do not depend on each other ---
#   the reference build+run that produces out0.txt,
#   the sanity compile of clang-7.1.0, the sanity compile of gcc-7.1.0
pids=()

launch reference check_reference
pids+=($LAST_PID)
REF_DIR=$LAST_DIR

launch sanity_clang check_sanity_clang
pids+=($LAST_PID)
launch sanity_gcc check_sanity_gcc
pids+=($LAST_PID)

wait_all "${pids[@]}"
pids=()

# the reference output of phase 1 is needed by phase 2
REF_FILE="$REF_DIR/out0.txt"

# --- phase 2: the checks that need the reference output ---
pids=()

for cc in "${GOODCC[@]}"; do
    launch "good_cc_${cc// /-}" check_good_cc "$cc" "$REF_FILE"
    pids+=($LAST_PID)
done

for cc in "${BADCC[@]}"; do
    launch "bad_cc_${cc// /-}" check_bad_cc "$cc"
    pids+=($LAST_PID)
done

wait_all "${pids[@]}"

exit 0
