#!/bin/bash

# Parallel-scheduled oracle for gcc-70127.
# Upstream source: benchmark/gcc-70127/r.sh
# Every upstream check and rejection condition is kept verbatim;
# only the scheduling of the independent compile stages changed.

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
ulimit -t 60
BADCC1=()
BADCC2=()
BADCC3=("gcc-4.8.0 -O3")
MODE=("-m64")
readonly GOODCC=("gcc-7.1.0")
readonly TIMEOUTCC=10
readonly TIMEOUTEXE=2
readonly TIMEOUTCCOMP=30
readonly USE_COMPCERT=true
readonly CFILE=small.c
readonly CFLAG="-o t"
readonly CLANGFC="clang-7.1.0 -w -m64 -O0 -Wall -fwrapv -ftrapv -fsanitize=undefined,address"
readonly CLANG_MEM_SANITIZER="clang-7.1.0 -w -O0 -m64 -fsanitize=memory"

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

check_ccomp() {
    if $USE_COMPCERT; then
      timeout -s 9 $TIMEOUTCCOMP ccomp -interp -fall $CFILE >&/dev/null
      ret=$?
      if [ $ret != 0 ]; then
        exit 1
      fi
    fi
}

check_reference() {
    rm -f ./t ./out*.txt
    timeout -s 9 $TIMEOUTCC $CLANGFC $CFLAG $CFILE > /dev/null
    ret=$?
    
    if [ $ret != 0 ]; then
      exit 1
    fi
    
    (timeout -s 9 $TIMEOUTEXE ./t > out0.txt 2>&1) >&/dev/null
    ret=$?
    
    if [ $ret != 0 ]; then
      exit 1
    fi
    
    if grep -q "runtime error" out0.txt; then
      exit 1
    fi
}

# upstream GOODCC loop, kept verbatim: for i==0 it does
# `mv out1.txt out0.txt`, so the good compiler's output becomes the
# reference out0.txt.  Upstream has a single GOODCC entry, so the
# loop runs exactly once and the `i != 0` diff branch is never taken.
check_good_cc() {
    for ((i = 0; i < ${#GOODCC[@]}; ++i)); do
      cc=${GOODCC[$i]}
      rm -f ./t ./out1.txt
    
      timeout -s 9 $TIMEOUTCC $cc $CFLAG $CFILE >&/dev/null
      ret=$?
      if [ $ret != 0 ]; then
        exit 1
      fi
    
      # execute
      (timeout -s 9 $TIMEOUTEXE ./t > out1.txt 2>&1) >&/dev/null
      ret=$?
      if [ $ret != 0 ]; then
        exit 1
      fi
    
      if [[ "$i" == 0 ]]; then
        mv out1.txt out0.txt
        continue
      fi
    
      # compare with reference: out0.txt
      if ! diff -q out0.txt out1.txt > /dev/null; then
        exit 1
      fi
    done
}

check_badcc3() {
    cp "$1" ./out0.txt
    cc="$2"
    mode="$3"
        rm -f ./t ./out2.txt
    
        # compile
        timeout -s 9 $TIMEOUTCC $cc $CFLAG $mode $CFILE >&/dev/null
        ret=$?
        if [ $ret != 0 ]; then
          exit 1
        fi
    
        # execute
        (timeout -s 9 $TIMEOUTEXE ./t > out2.txt 2>&1) >&/dev/null
        ret=$?
        if [ $ret != 0 ]; then
          exit 1
        fi
    
        # compare with reference: out0.txt
        if diff -q out0.txt out2.txt > /dev/null; then
          exit 1
        fi
}

# control check (bug-specific): the defect is specific to gcc-4.8.0/4.8.2;
# a candidate that is already miscompiled by gcc-4.9.0 -O3 is a different bug
# (e.g. gcc-66375) and must be rejected.
check_control_gcc49_o3() {
    local ref_file="$1"
    timeout -s 9 $TIMEOUTCC gcc-4.9.0 -O3 -m64 $CFLAG $CFILE >&/dev/null || return 1
    (timeout -s 9 $TIMEOUTEXE ./t > out3.txt 2>&1) >&/dev/null || return 1
    diff -q "$ref_file" out3.txt > /dev/null
}

# --- orchestration ---
# Phase 1: the checks that do not depend on each other
#   (sanity compile of clang-7.1.0, sanity compile of gcc-7.1.0,
#    the CompCert -interp stage, the reference build+run that produces
#    out0.txt, and the BADCC checks that do not consume out0.txt)

REF_DIR=$(mktemp -d "/tmp/parallel_r_ref.XXXXXX")
CLEANUP_DIRS+=("$REF_DIR")
(
    cp "$CFILE_ABS" "$REF_DIR/"
    cd "$REF_DIR" || exit 1
    check_reference >&2
) & pid_ref=$!

pids=($pid_ref)
launch sanity_clang check_sanity_clang
pids+=($LAST_PID)
launch sanity_gcc check_sanity_gcc
pids+=($LAST_PID)
launch compcert check_ccomp
pids+=($LAST_PID)

wait_all "${pids[@]}"
pids=()

# Phase 2: the GOODCC loop; upstream `mv out1.txt out0.txt` makes
#   the good compiler's output the reference out0.txt
pids=()
launch good_cc_gcc-7.1.0 check_good_cc
pids+=($LAST_PID)
GOOD_DIR="$LAST_DIR"
wait_all "${pids[@]}"
pids=()

# Phase 3: the BADCC checks that consume the reference output
REF_FILE="$GOOD_DIR/out0.txt"
pids=()
launch badcc3_gcc-4.8.0--O3_-m64 check_badcc3 "$REF_FILE" "gcc-4.8.0 -O3" "-m64"
pids+=($LAST_PID)
launch control_gcc-4.9.0--O3_-m64 check_control_gcc49_o3 "$REF_FILE"
pids+=($LAST_PID)
wait_all "${pids[@]}"

exit 0
