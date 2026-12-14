#!/bin/bash

# Parallel-scheduled oracle for gcc-61047.
#
# The checks are the upstream benchmark oracle of this bug
# (/home/xyzboom/Code/perses-semashrink/benchmark/gcc-61047/r.sh); only the scheduling changes: the
# independent stages run concurrently.  Every stage runs in its
# own temporary directory, because the upstream stages share the
# names t, out0.txt, out1.txt and out2.txt.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---

CFILE=small.c
ulimit -t 20

# need to configure this part
BADCC1=() # compilation failures
BADCC2=("gcc-4.9.0 -m32 -O1")
BADCC3=()
GOODCC=("gcc-7.1.0 -m32 -O1")
TIMEOUTCC=6
TIMEOUTEXE=2
TIMEOUTCCOMP=10
CFLAG="-o t"
CLANGFC="clang-trunk -m64 -O0 -Wall -fwrapv -ftrapv -fsanitize=undefined"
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

# --- checks ---

# Undefined-behaviour check, clang part (upstream UB check)
check_sanity_clang() {
    timeout -s 9 $TIMEOUTCC clang-trunk -pedantic -Wall -Wsystem-headers -O0 -c $CFILE > out.txt 2>&1 \
    && ! grep 'conversions than data arguments' out.txt \
    &&
    ! grep 'ordered comparison between pointer' out.txt \
    && ! grep 'eliding middle term' out.txt \
    && ! grep 'end of non-void function' out.txt \
    && ! grep 'invalid in C99' out.txt \
    && ! grep 'specifies type' out.txt \
    && ! grep 'should return a value' out.txt \
    &&
    ! grep 'incompatible pointer to' out.txt \
    && ! grep 'incompatible integer to' out.txt \
    && ! grep 'type specifier missing' out.txt
}

# Undefined-behaviour check, gcc part (upstream UB check)
check_sanity_gcc() {
    timeout -s 9 $TIMEOUTCC gcc-trunk -Wall -Wextra -Wsystem-headers -O0 $CFILE > outa.txt 2>&1 \
    &&
    ! grep 'division by zero' outa.txt \
    && ! grep 'without a cast' outa.txt \
    && ! grep 'control reaches end' outa.txt \
    && ! grep 'return type defaults' outa.txt \
    &&
    ! grep 'useless type name in empty declaration' outa.txt \
    && ! grep 'no semicolon at end' outa.txt \
    && ! grep 'type defaults to' outa.txt \
    && ! grep 'too few arguments for format' outa.txt \
    && ! grep 'incompatible pointer' outa.txt \
    && ! grep 'ordered comparison of pointer with integer' outa.txt \
    && ! grep 'declaration does not declare anything' outa.txt \
    && ! grep 'expects type' outa.txt \
    &&
    ! grep 'incompatible implicit' outa.txt \
    && ! grep 'excess elements in struct initializer' outa.txt \
    && ! grep 'return type of \‘main\’ is not \‘int\’' outa.txt \
    && ! grep 'comparison between pointer and integer' outa.txt #&&\
}

# CompCert check (upstream "compcert first" stage)
check_ccomp() {
    timeout -s 9 $TIMEOUTCCOMP ccomp -interp -fall $CFILE >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi
}


# Reference generation (out0.txt) -- upstream "@ clangtkfc @ -O0" stage
check_reference() {
    rm -f ./t ./out*.txt

    timeout -s 9 $TIMEOUTCC $CLANGFC $CFLAG  $CFILE >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    (timeout -s 9 $TIMEOUTEXE ./t > out0.txt 2>&1) >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    if grep -q "runtime error" out0.txt; then
        return 1
    fi
}


# Good compiler check (upstream GOODCC loop)
check_good_cc() {
    local cc="$1"
    local ref_file="$2"

    rm -f ./t ./out1.txt

    timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    (timeout -s 9 $TIMEOUTEXE ./t > out1.txt 2>&1) >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    # compare with reference: out0.txt
    if ! diff -q "$ref_file" out1.txt > /dev/null; then
        return 1
    fi
}


# Bad compiler check: the compiled program crashes (upstream BADCC2 loop)
check_bad_cc2() {
    local cc="$1"

    rm -f ./t ./out2.txt

    # compile
    timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    # execute
    (timeout -s 9 $TIMEOUTEXE ./t > out2.txt 2>&1) >&/dev/null
    ret=$?
    if [ $ret != 139 ]; then
        return 1
    fi

    # grep error message
    (sh -c ./t) > out2.txt 2>&1
    if ! grep "Segmentation fault" out2.txt > /dev/null; then
        return 1
    fi
}


# --- phase 1: the checks that do not depend on each other ---
pids=()

launch reference check_reference
pids+=($LAST_PID)
REF_DIR=$LAST_DIR

launch ccomp check_ccomp
pids+=($LAST_PID)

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

launch "good_cc_gcc-7.1.0--m32--O1" check_good_cc "gcc-7.1.0 -m32 -O1" "$REF_FILE"
pids+=($LAST_PID)

launch "bad_cc2_gcc-4.9.0--m32--O1" check_bad_cc2 "gcc-4.9.0 -m32 -O1"
pids+=($LAST_PID)

wait_all "${pids[@]}"

exit 0

# --- deviations from the upstream script ---
# upstream copies the candidate into $DIR/... when the reference stage fails; $DIR is unset upstream as well, so that copy always fails and only produces a diagnostic -- it is not a check and is not reproduced here
