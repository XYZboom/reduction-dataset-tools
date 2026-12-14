#!/bin/bash

# Parallel-scheduled oracle for xml-1e9bc83-2.
#
# The checks are the upstream Perses oracle of this bug
# (benchmark/xml/xml-1e9bc83-2/r.sh); only the scheduling changes: the three runs
# (the reference implementation, the BaseX version of the bug and the fixed
# BaseX version) do not depend on each other and run concurrently.  Each run
# happens in its own temporary directory, because the upstream runs share the
# names <name>_raw_result.xml and <name>_processed_result.txt.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
ulimit -t 60

TIMEOUT=30

GOOD_VERSION="1e9bc83"
BAD_VERSION="816b386"

if [ -z "${XML_JAR_DIR}" ]; then
  echo "Error: XML_JAR_DIR is not set."
  exit 1
fi

readonly FILE="input.xml"
QUERY='declare namespace XcVhp ="MDZqNWkphbnK";declare namespace xL ="eNjcLqxrGSZ";declare namespace Rjd ="MDZqNWkphbnK";declare namespace Bf ="ICGXMn";declare namespace XRXV ="xDepjA";declare namespace JbfIA ="wYJeJxRGCwLQnbKjReR";declare namespace ISVt ="YxDv";declare namespace I ="dHkFqPPU";//*[(reverse(boolean(reverse((. = <A>2</A>) != true())) ! ((. or false()) or false(),(. ! (. castable as xs:integer)) castable as xs:string)) = () and boolean(count(subsequence(reverse(./descendant-or-self::*/(/X8/C17/N11/O5/H20/H9/S12/B24)) = (), 5)))) or boolean(last() mod -9335984661) or true()]/preceding-sibling::JbfIA:W13/ancestor::W2[(./descendant::xL:Z16[not(boolean(count(subsequence(., 4, 52))))] = () or boolean(. ! .)) and (head(.) = <A>2</A> or not(head(head(node-name() ! .)) castable as xs:duration))]/JbfIA:W13[boolean(./descendant::*//L7) or not(count(boolean(.)) <= 1411478101)]//*'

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

# The reference implementation: Saxon.
check_reference() {
    echo $QUERY > query.xq
    timeout -s 9 $TIMEOUT java -cp "${XML_JAR_DIR}/saxon-he-12.4.jar:${XML_JAR_DIR}/xmlresolver-5.2.0.jar" \
      net.sf.saxon.Query -s:./input.xml -q:./query.xq > saxon_raw_result.xml 2>&1
}

# The BaseX version of the bug.
check_basex_bad() {
    echo $QUERY > query.xq
    timeout -s 9 $TIMEOUT java -cp "${XML_JAR_DIR}/basex-${BAD_VERSION}.jar" \
      org.basex.BaseX -i input.xml query.xq > basex_bad_raw_result.xml 2>&1
}

# The fixed BaseX version.
check_basex_good() {
    echo $QUERY > query.xq
    timeout -s 9 $TIMEOUT java -cp "${XML_JAR_DIR}/basex-${GOOD_VERSION}.jar" \
      org.basex.BaseX -i input.xml query.xq > basex_good_raw_result.xml 2>&1
}

# ------------------------------------------------------------------------------
# The three runs do not depend on each other
# ------------------------------------------------------------------------------
launch reference check_reference; pid_reference=$LAST_PID; dir_reference=$LAST_DIR
launch basex_bad check_basex_bad; pid_basex_bad=$LAST_PID; dir_basex_bad=$LAST_DIR
launch basex_good check_basex_good; pid_basex_good=$LAST_PID; dir_basex_good=$LAST_DIR

wait_all "$pid_reference" "$pid_basex_bad" "$pid_basex_good"

# ------------------------------------------------------------------------------
# Process the three answers
# ------------------------------------------------------------------------------
grep -o 'id="[^"]*"' "${dir_reference}/saxon_raw_result.xml" \
  | grep -v '^[[:space:]]*$' > "${dir_reference}/saxon_processed_result.txt"

grep -o 'id="[^"]*"' "${dir_basex_bad}/basex_bad_raw_result.xml" \
  | grep -v '^[[:space:]]*$' > "${dir_basex_bad}/basex_bad_processed_result.txt"

grep -o 'id="[^"]*"' "${dir_basex_good}/basex_good_raw_result.xml" \
  | grep -v '^[[:space:]]*$' > "${dir_basex_good}/basex_good_processed_result.txt"

# the output of bad basex version should be different from the output of reference
if diff "${dir_reference}/saxon_processed_result.txt" \
    "${dir_basex_bad}/basex_bad_processed_result.txt" > /dev/null 2>&1; then
  exit 1
fi

# the output of good basex version should be the same as the output of reference
if ! diff "${dir_reference}/saxon_processed_result.txt" \
    "${dir_basex_good}/basex_good_processed_result.txt" > /dev/null 2>&1; then
  exit 1
fi

exit 0
