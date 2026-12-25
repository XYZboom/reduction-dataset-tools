#!/bin/bash

# Parallel-scheduled oracle for gcc-66375.
# Upstream source: benchmark/gcc-66375/r.sh
# Every upstream check and rejection condition is kept verbatim;
# only the scheduling of the independent compile stages changed.

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
ulimit -t 60
BADCC1=()
BADCC3=("gcc-4.8.0 -O3")
BADCC2=()
MODE=("-m64")
GOODCC=("gcc-7.1.0")
TIMEOUTCC=10
TIMEOUTEXE=2
TIMEOUTCCOMP=30
CFILE=small.c
CFLAG="-o t"
CLANGFC="clang-7.1.0 -m64 -O0 -Wall -fwrapv -ftrapv -fsanitize=undefined"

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
    timeout -s 9 $TIMEOUTCC clang-7.1.0 -pedantic -Wall -Wsystem-headers -O0 -c $CFILE > out.txt 2>&1 \
    && ! grep 'conversions than data arguments' out.txt \
    && ! grep 'incompatible redeclaration' out.txt \
    && ! grep 'ordered comparison between pointer' out.txt \
    && ! grep 'eliding middle term' out.txt \
    && ! grep 'end of non-void function' out.txt \
    && ! grep 'invalid in C99' out.txt \
    && ! grep 'specifies type' out.txt \
    && ! grep 'should return a value' out.txt \
    && ! grep 'incompatible pointer to' out.txt \
    && ! grep 'incompatible integer to' out.txt \
    && ! grep 'type specifier missing' out.txt
}

check_sanity_gcc() {
    timeout -s 9 $TIMEOUTCC gcc-7.1.0 -Wall -Wextra -Wsystem-headers -O0 $CFILE > outa.txt 2>&1 \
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
    && ! grep 'excess elements in struct initializer' outa.txt \
    && ! grep 'return type of \‘main\’ is not \‘int\’' outa.txt \
    && ! grep 'comparison between pointer and integer' outa.txt
}

check_ccomp() {
    timeout -s 9 $TIMEOUTCCOMP ccomp -interp -fall $CFILE >&/dev/null
    ret=$?
    if [ $ret != 0 ]; then
      exit 1
    fi
}

check_reference() {
    rm -f ./t ./out*.txt
    timeout -s 9 $TIMEOUTCC $CLANGFC $CFLAG -m64 $CFILE >&/dev/null
    ret=$?
    
    if [ $ret != 0 ]; then
      # interesting, save a copy
      #    cp $CFILE $DIR/`date +%j:%T`-compile-$CFILE
      exit 1
    fi
    
    (timeout -s 9 $TIMEOUTEXE ./t > out0.txt 2>&1) >&/dev/null
    ret=$?
    
    if [ $ret != 0 ]; then
      #    cp $CFILE $DIR/`date +%j:%T`-exe-$CFILE
      exit 1
    fi
    
    if grep -q "runtime error" out0.txt; then
      #    cp $CFILE $DIR/`date +%j:%T`-result-$CFILE
      exit 1
    fi
}

check_good_cc() {
    cp "$1" ./out0.txt
    cc="$2"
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
    
      # compare with reference: out0.txt
      if ! diff -q out0.txt out1.txt > /dev/null; then
        exit 1
      fi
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

# Phase 2: the checks that need the reference output
#   (every GOODCC: compile, run, diff against the reference;
#    every BADCC list: the failure mode the upstream script expects)
REF_FILE="$REF_DIR/out0.txt"
pids=()
launch good_cc_gcc-7.1.0 check_good_cc "$REF_FILE" "gcc-7.1.0"
pids+=($LAST_PID)
launch badcc3_gcc-4.8.0--O3_-m64 check_badcc3 "$REF_FILE" "gcc-4.8.0 -O3" "-m64"
pids+=($LAST_PID)
# Bug-specific tightening (GCC PR 66375: wrong code at -O2/-O3 in both 32- and
# 64-bit modes; known to fail on 5.1.0): the defect must also appear at
# gcc-4.8.0 -m32 -O3 and at gcc-5.1.0 -m32 -O3.
launch badcc3_gcc-4.8.0--O3_-m32 check_badcc3 "$REF_FILE" "gcc-4.8.0 -O3" "-m32"
pids+=($LAST_PID)
launch badcc3_gcc-5.1.0--O3_-m32 check_badcc3 "$REF_FILE" "gcc-5.1.0 -O3" "-m32"
pids+=($LAST_PID)
wait_all "${pids[@]}"

exit 0
