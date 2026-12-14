#!/bin/bash

# ---------------------------------------------------------------------------
# Parallel-scheduled oracle for clang-19595.
#
# This is the upstream Perses oracle benchmark/clang-19595/r.sh with the same
# checks and the same verdicts, but with the independent compile stages
# scheduled concurrently.  Each concurrent job runs in its own temporary
# directory (the upstream stages share the names t, out0.txt, out1.txt,
# out2.txt).
# ---------------------------------------------------------------------------



# Longest per-process wall cap in this script is 10s (enforced by `timeout`);
# set the CPU limit to 2x=20s so real runs finish, but a process that outlives
# `timeout` (e.g. a compiler grandchild orphaned when its driver was SIGKILLed) is
# reaped by the kernel via RLIMIT_CPU, which `timeout` cannot reach across reparenting.
# The value below is in CPU seconds (ulimit -t sets RLIMIT_CPU).
ulimit -t 20

# need to configure this part
BADCC1=("clang-3.4.2 -m32 -O2") # compilation failures
BADCC2=()                       # exec failures
BADCC3=()                       # wrong results
GOODCC=("clang-3.6.0 -m32 -O2")
TIMEOUTBAD=10
TIMEOUTCC=3
TIMEOUTEXE=2
TIMEOUTCCOMP=8
CFLAG="-o t"
CLANGFC="clang-7.1.0 -m32 -O0 -Wall -fwrapv -ftrapv -fsanitize=undefined"

#################################################################################
CFILE=small.c


# ------------------------------------------------------------------------------
# Scheduler
# ------------------------------------------------------------------------------
WORK_DIR=$(pwd)
CFILE_ABS="$WORK_DIR/$CFILE"

rm -f out*.txt

CLEANUP_DIRS=()
cleanup() {
    for dir in "${CLEANUP_DIRS[@]}"; do
        rm -rf "$dir"
    done
}
trap cleanup EXIT

# launch <label> <function> [args...] -- run the function in its own temporary
# directory, concurrently with the other launched jobs.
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

# wait_all <pid>... -- wait for all jobs; if any of them failed, kill the rest
# and exit 1 (the same verdict as the serial upstream script).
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
        count=$((count - 1))
    done
}


# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# Sanity check for the undefined-behaviour warnings of clang-7.1.0
check_sanity_clang() {
      timeout -s 9 $TIMEOUTCC clang-7.1.0 -pedantic -Wall -Wsystem-headers -O0 -c $CFILE > out.txt 2>&1 \
        && ! grep 'conversions than data arguments' out.txt \
        && ! grep 'incompatible redeclaration' out.txt \
        && ! grep 'ordered comparison between pointer' out.txt \
        && ! grep 'eliding middle term' out.txt \
        && ! grep 'end of non-void function' out.txt \
        && ! grep 'invalid in C99' out.txt \
        && ! grep 'specifies type' out.txt \
        && ! grep 'should return a value' out.txt \
        && ! grep 'uninitialized' out.txt \
        && ! grep 'incompatible pointer to' out.txt \
        && ! grep 'incompatible integer to' out.txt \
        && ! grep 'type specifier missing' out.txt
}

# Sanity check for the undefined-behaviour warnings of gcc-7.1.0
check_sanity_gcc() {
    timeout -s 9 $TIMEOUTCC gcc-7.1.0 -Wall -Wextra -Wsystem-headers -O0 $CFILE > outa.txt 2>&1 \
        && ! grep uninitialized outa.txt \
        && ! grep 'division by zero' outa.txt \
        && ! grep 'without a cast' outa.txt \
        && ! grep 'control reaches end' outa.txt \
        && ! grep 'return type defaults' outa.txt \
        && ! grep 'cast from pointer to integer' outa.txt \
        && ! grep 'useless type name in empty declaration' outa.txt \
        && ! grep 'no semicolon at end' outa.txt \
        && ! grep 'type defaults to' outa.txt \
        && ! grep 'too few arguments for format' outa.txt \
        && ! grep 'incompatible pointer' outa.txt \
        && ! grep 'ordered comparison of pointer with integer' outa.txt \
        && ! grep 'declaration does not declare anything' outa.txt \
        && ! grep 'expects type' outa.txt \
        && ! grep 'pointer from integer' outa.txt \
        && ! grep 'incompatible implicit' outa.txt \
        && ! grep 'excess elements in struct initializer' outa.txt \
        && ! grep 'return type of \‘main\’ is not \‘int\’' outa.txt \
        && ! grep 'comparison between pointer and integer' outa.txt #&&\
}


# Reference build+run: produces out0.txt
check_reference() {
    rm -f ./t ./out*.txt
    timeout -s 9 $TIMEOUTCC $CLANGFC $CFLAG $CFILE >&/dev/null
    local ret=$?
    if [ $ret != 0 ]; then

        # interesting, save a copy
        cp $CFILE $DIR/$(date +%j:%T)-compile-$CFILE
        return 1
    fi

    (timeout -s 9 $TIMEOUTEXE ./t > out0.txt 2>&1) >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then

        # interesting, save a copy
        cp $CFILE $DIR/$(date +%j:%T)-exe-$CFILE
        return 1
    fi

    if grep -q "runtime error" out0.txt; then

        # interesting, save a copy
        cp $CFILE $DIR/$(date +%j:%T)-result-$CFILE
        return 1
    fi
    return 0
}


# Good compiler check: compile, run, and compare with the reference output
check_good_cc() {
    local cc="$1"
    local ref_file="$2"
    rm -f ./t ./out1.txt

    timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null
    local ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    # execute
    (timeout -s 9 $TIMEOUTEXE ./t > out1.txt 2>&1) >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    # compare with reference: out0.txt
    if ! diff -q "$ref_file" out1.txt > /dev/null; then
        return 1
    fi
    return 0
}


# BADCC1 (compilation failures): the compilation has to be killed (137)
check_bad_cc1() {
    local cc="$1"
    rm -f ./t ./out2.txt
    timeout -s 9 $TIMEOUTBAD $cc $CFLAG $CFILE >&/dev/null
    local ret=$?
    if [ $ret -ne 137 ]; then
        return 1
    fi
    return 0
}


# CompCert interpreter stage (upstream: "compcert first")
check_ccomp() {
    timeout -s 9 $TIMEOUTCCOMP ccomp -interp -fall $CFILE >&/dev/null
    local ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi
    return 0
}


# ------------------------------------------------------------------------------
# Phase 1: the checks that do not depend on each other
# ------------------------------------------------------------------------------
reference_dir=$(mktemp -d "/tmp/parallel_r_reference.XXXXXX")
CLEANUP_DIRS+=("$reference_dir")

(
    cp "$CFILE_ABS" "$reference_dir/" || exit 1
    cd "$reference_dir" || exit 1
    check_reference
) & pid_ref=$!

pids=($pid_ref)
    launch ccomp check_ccomp
    pids+=($LAST_PID)

launch sanity_clang check_sanity_clang
pids+=($LAST_PID)
launch sanity_gcc check_sanity_gcc
pids+=($LAST_PID)

wait_all "${pids[@]}"
pids=()

# If we are here, the reference output is ready.
REF_FILE="$reference_dir/out0.txt"


# ------------------------------------------------------------------------------
# Phase 2: the checks that need the reference output
# ------------------------------------------------------------------------------
pids=()
for cc in "${GOODCC[@]}"; do
    launch "good_cc_${cc// /-}" check_good_cc "$cc" "$REF_FILE"
    pids+=($LAST_PID)
done
for cc in "${BADCC1[@]}"; do
    launch "bad_cc_${cc// /-}" check_bad_cc1 "$cc"
    pids+=($LAST_PID)
done
wait_all "${pids[@]}"

exit 0
