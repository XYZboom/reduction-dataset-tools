#!/bin/bash

# Parallel-scheduled oracle for gcc-60452 (GCC PR 60452).
#
# Derived from the GCC PR 60452 bug report (wrong code at -O1 with large
# offsets in the frame): the test case compiles under gcc-4.8.2 -m32 -O1 and
# crashes at run time (exit 139), while gcc-4.9.0 / gcc-5.1.0 and the sanitizer
# reference run cleanly.  The independent stages are scheduled concurrently;
# each stage runs in its own temporary directory.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect

# --- configuration: GCC PR 60452 (GCC 4.8.2 fails at -O1; GCC 4.9.0/5.1.0 fixed) ---
ulimit -t 20

# need to configure this part
BADCC1=() # compilation failures
BADCC2=("gcc-4.8.2 -m32 -O1" "gcc-4.8.2 -m64 -O1")
BADCC3=() # wrong results
GOODCC=("gcc-4.9.0 -m32 -O1" "gcc-5.1.0 -m32 -O1")
TIMEOUTCC=10
TIMEOUTEXE=5
TIMEOUTCCOMP=10
CFILE=small.c
CFLAG="-o t"
CLANGFC="clang-7.1.0 -m32 -O0 -Wall -fwrapv -ftrapv -fsanitize=undefined"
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
    timeout -s 9 $TIMEOUTCC clang-7.1.0 -pedantic -Wall -Wsystem-headers -O0 -c $CFILE > out.txt 2>&1 \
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
    gcc-7.1.0 -Wall -Wextra -Wsystem-headers -O0 $CFILE > outa.txt 2>&1 \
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


# Bad compiler check: the compiled program crashes (GCC PR 60452, exit 139)
check_bad_cc2() {
    local cc="$1"

    rm -f ./t ./out2.txt

    # compile
    timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
        return 1
    fi

    # execute: must die with SIGSEGV (128 + 11 = 139)
    (timeout -s 9 $TIMEOUTEXE ./t > out2.txt 2>&1) >&/dev/null
    ret=$?
    if [ $ret -ne 139 ]; then
        return 1
    fi
    return 0
}



# Control check (bug-specific): GCC PR 60452 miscompiles only at -O1; the same
# program compiled with gcc-4.8.2 -m32 -O2 must run cleanly and match the
# reference output.
check_control_gcc48_o2() {
    local cc="$1"
    local ref_file="$2"

    rm -f ./t ./outc.txt
    timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > outc.txt 2>&1) >&/dev/null || return 1
    diff -q "$ref_file" outc.txt > /dev/null || return 1
    return 0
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

for cc in "${GOODCC[@]}"; do
    launch "good_cc_${cc// /-}" check_good_cc "$cc" "$REF_FILE"
    pids+=($LAST_PID)
done
for cc in "${BADCC2[@]}"; do
    launch "bad_cc2_${cc// /-}" check_bad_cc2 "$cc"
    pids+=($LAST_PID)
done
launch control_gcc-4.8.2--m32-O2 check_control_gcc48_o2 "gcc-4.8.2 -m32 -O2" "$REF_FILE"
pids+=($LAST_PID)

wait_all "${pids[@]}"

exit 0
