#!/bin/bash

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---

# Longest per-process wall cap in this script is 20s (enforced by `timeout`);
# set the CPU limit to 2x=40s so real runs finish, but a process that outlives
# `timeout` (e.g. a compiler grandchild orphaned when its driver was SIGKILLed) is
# reaped by the kernel via RLIMIT_CPU, which `timeout` cannot reach across reparenting.
# The value below is in CPU seconds (ulimit -t sets RLIMIT_CPU).
ulimit -t 40
BADCC1=()
BADCC2=()
BADCC3=("clang-3.7.0 -O3")
MODE=("-m32")

# need to configure this part
#BADCC1=("clang-7.1.0 -O3")  # compilation failures
#BADCC2=() # exec failures
#BADCC3=() # wrong results
#MODE=-m64

readonly GOODCC=("gcc-4.8.0 -m32 -O0")

readonly TIMEOUTCC=20
readonly TIMEOUTEXE=5
readonly TIMEOUTCCOMP=20
# flag to control whether to use CompCert to validate the test program.
readonly USE_COMPCERT=true
readonly CFILE=small.c
readonly CFLAG="-o t"
readonly CLANGFC="clang-7.1.0 -w -m64 -O0 -Wall -fwrapv -ftrapv -fsanitize=undefined,address"

# --- scheduler ---------------------------------------------------------
WORK_DIR=$(pwd)
CFILE_ABS="$WORK_DIR/$CFILE"

CLEANUP_DIRS=()
cleanup() { for dir in "${CLEANUP_DIRS[@]}"; do rm -rf "$dir"; done; }
trap cleanup EXIT

SHARED_DIR=$(mktemp -d "/tmp/parallel_r_shared.XXXXXX")
CLEANUP_DIRS+=("$SHARED_DIR")
REF_FILE="$SHARED_DIR/out0.txt"        # reference output of the CLANGFC stage
GOOD0_FILE="$SHARED_DIR/good0.txt"     # reference output of GOODCC[0] (index-style upstream scripts)

# launch <label> <function> [args...] -- runs the function in its own
# temporary directory, concurrently with the other launched jobs
launch() {
    local label=$1
    shift
    local tmp_dir
    tmp_dir=$(mktemp -d "/tmp/parallel_r_$label.XXXXXX")
    CLEANUP_DIRS+=("$tmp_dir")

    (
        cp "$CFILE_ABS" "$tmp_dir/" || exit 1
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
    local status
    while [ "$count" -gt 0 ]; do
        wait -n
        status=$?
        if [ "$status" -ne 0 ]; then
            kill "${pids[@]}" 2>/dev/null
            wait 2>/dev/null
            exit 1
        fi
        count=$((count - 1))
    done
}

# --- phase-1 jobs: the checks that do not depend on each other ----------

# sanity compile of clang with the upstream warning filters
check_sanity_clang() {
    timeout -s 9 $TIMEOUTCC clang-7.1.0 -Wfatal-errors -pedantic -Wall -Wsystem-headers -O0 -c $CFILE > out.txt 2>&1 \
    && ! grep -q 'conversions than data arguments' out.txt \
    && ! grep -q 'incompatible redeclaration' out.txt \
    && ! grep -q 'ordered comparison between pointer' out.txt \
    && ! grep -q 'eliding middle term' out.txt \
    && ! grep -q 'invalid in C99' out.txt \
    && ! grep -q 'specifies type' out.txt \
    && ! grep -q 'should return a value' out.txt \
    && ! grep -q 'incompatible pointer to' out.txt \
    && ! grep -q 'incompatible integer to' out.txt \
    && ! grep -q 'type specifier missing' out.txt
}

# sanity compile of gcc with the upstream warning filters
check_sanity_gcc() {
    timeout -s 9 $TIMEOUTCC gcc-7.1.0 -Wfatal-errors -Wall -Wextra -Wsystem-headers -O0 $CFILE > outa.txt 2>&1 \
    && ! grep -q 'division by zero' outa.txt \
    && ! grep -q 'without a cast' outa.txt \
    && ! grep -q 'return type defaults' outa.txt \
    && ! grep -q 'cast from pointer to integer' outa.txt \
    && ! grep -q 'useless type name in empty declaration' outa.txt \
    && ! grep -q 'no semicolon at end' outa.txt \
    && ! grep -q 'type defaults to' outa.txt \
    && ! grep -q 'too few arguments for format' outa.txt \
    && ! grep -q 'incompatible pointer' outa.txt \
    && ! grep -q 'ordered comparison of pointer with integer' outa.txt \
    && ! grep -q 'declaration does not declare anything' outa.txt \
    && ! grep -q 'expects type' outa.txt \
    && ! grep -q 'pointer from integer' outa.txt \
    && ! grep -q 'excess elements in struct initializer' outa.txt \
    && ! grep -q 'return type of \‘main\’ is not \‘int\’' outa.txt \
    && ! grep -q 'comparison between pointer and integer' outa.txt
}

# CompCert validation stage (upstream: mandatory, independent of the
# other stages)
check_compcert() {
    timeout -s 9 $TIMEOUTCCOMP ccomp -interp -fall $CFILE >&/dev/null
}

# reference build + run, producing out0.txt
check_reference() {
    timeout -s 9 $TIMEOUTCC $CLANGFC $CFLAG $CFILE > /dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > out0.txt 2>&1) >&/dev/null || return 1
    if grep -q "runtime error" out0.txt; then
        return 1
    fi

    cp out0.txt "$REF_FILE" || return 1
}

# good compiler: compile, run, and reproduce the reference output
check_good_cc() {
    local cc="$1"
    local ref_file="$2"

    timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > out1.txt 2>&1) >&/dev/null || return 1
    diff -q "$ref_file" out1.txt > /dev/null
}

# good compiler at index 0: its output becomes the reference out0.txt
check_good_cc_first() {
    local cc="$1"
    local out_file="$2"

    timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > out1.txt 2>&1) >&/dev/null || return 1
    cp out1.txt "$out_file" || return 1
}

# bad compiler: the upstream script expects the crash signature in the
# compiler output
check_bad_cc_ice() {
    local cc="$1"
    local mode="$2"

    (timeout -s 9 $TIMEOUTCC $cc $CFLAG $mode $CFILE > out2.txt 2>&1) >&/dev/null
    grep -q 'internal compiler error' out2.txt \
      || grep -q 'PLEASE ATTACH THE FOLLOWING FILES TO THE BUG REPORT' out2.txt \
      || grep -q 'clang: error: linker command failed with exit code 1 (use -v to see invocation)' out2.txt
}

# bad compiler: the upstream script expects a specific execution exit code
check_bad_cc_exec() {
    local cc="$1"
    local mode="$2"
    local expected="$3"

    timeout -s 9 $TIMEOUTCC $cc $CFLAG $mode $CFILE >&/dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > out2.txt 2>&1) >&/dev/null
    local ret=$?
    [ "$ret" -eq "$expected" ]
}

# bad compiler: the upstream script expects a wrong (different) result
check_bad_cc_wrong() {
    local cc="$1"
    local mode="$2"
    local ref_file="$3"

    timeout -s 9 $TIMEOUTCC $cc $CFLAG $mode $CFILE >&/dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > out2.txt 2>&1) >&/dev/null || return 1
    if diff -q "$ref_file" out2.txt > /dev/null; then
        return 1
    fi
    return 0
}

# control check (bug-specific): the defect is only present at -O2 and -O3
# (LLVM PR 27137); a candidate that is already miscompiled at clang-3.6.0 -O1
# is a different bug (e.g. LLVM PR 26350) and must be rejected.
check_control_clang36_o1() {
    local ref_file="$1"

    timeout -s 9 $TIMEOUTCC clang-3.6.0 -m32 -O1 $CFLAG $CFILE >&/dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > out3.txt 2>&1) >&/dev/null || return 1
    diff -q "$ref_file" out3.txt > /dev/null
}

# --- phase 1: the checks that do not depend on each other ---------------
pids=()
launch sanity_clang check_sanity_clang
pids+=("$LAST_PID")
launch sanity_gcc check_sanity_gcc
pids+=("$LAST_PID")
launch compcert check_compcert
pids+=("$LAST_PID")
launch reference check_reference
pids+=("$LAST_PID")
wait_all "${pids[@]}"
pids=()

# --- phase 2: GOODCC[0] (produces the reference) and the failure-mode
#     checks that do not need the reference output
pids=()
if [ "${#GOODCC[@]}" -gt 0 ]; then
    launch good_0 check_good_cc_first "${GOODCC[0]}" "$GOOD0_FILE"
    pids+=("$LAST_PID")
fi
for cc in "${BADCC1[@]}"; do
    for mode in "${MODE[@]}"; do
        launch "bad1_${cc// /-}" check_bad_cc_ice "$cc" "$mode"
        pids+=("$LAST_PID")
    done
done
for cc in "${BADCC2[@]}"; do
    for mode in "${MODE[@]}"; do
        launch "bad2_${cc// /-}" check_bad_cc_exec "$cc" "$mode" "137"
        pids+=("$LAST_PID")
    done
done

wait_all "${pids[@]}"
pids=()

# --- phase 3: the checks that need the reference output -------
REF="$REF_FILE"
if [ "${#GOODCC[@]}" -gt 0 ]; then
    REF="$GOOD0_FILE"
fi
pids=()
for ((i = 1; i < ${#GOODCC[@]}; i++)); do
    launch "good_$i" check_good_cc "${GOODCC[$i]}" "$REF"
    pids+=("$LAST_PID")
done
for cc in "${BADCC3[@]}"; do
    for mode in "${MODE[@]}"; do
        launch "bad3_${cc// /-}" check_bad_cc_wrong "$cc" "$mode" "$REF"
        pids+=("$LAST_PID")
    done
done
launch "control_clang-3.6.0--O1--m32" check_control_clang36_o1 "$REF"
pids+=("$LAST_PID")
wait_all "${pids[@]}"

exit 0
