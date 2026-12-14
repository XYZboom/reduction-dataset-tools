#!/bin/bash

# Parallel-scheduled oracle for xml-1e9bc83-4.
#
# The checks are the upstream Perses oracle of this bug
# (benchmark/xml/xml-1e9bc83-4/r.sh); only the scheduling changes: the three runs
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
QUERY='declare namespace cPf ="Yz";declare namespace epDig ="ORjLoTVNxGpCRkDWrvr";declare namespace GM ="dxBB";declare namespace WWk ="PTRAuxfEpxgZi";declare namespace l ="Yz";declare namespace kXXyq ="ORjLoTVNxGpCRkDWrvr";//Y16[(boolean(reverse(.)) and (not(boolean(substring(reverse(local-name()), 16, 3) ! string-length(translate(., "!L4e9", "WB")))) or contains(namespace-uri-from-QName(node-name()), "85.`a  qnYM^3SiL(| iE") = true())) and not((@e10) > 80100.484)]/*[boolean(boolean(position()))]/following::U31[(. = <A>2</A> or boolean(last())) and (boolean(./ancestor::E8/*) or boolean(count(.)))]/descendant-or-self::*/(/E8/S6/B1/S13/U31)[(boolean(boolean(boolean(last())) castable as xs:string) and not(boolean(count(subsequence(head(head(node-name())), 40, 7) ! .)))) and not(tail(subsequence(./preceding-sibling::*/(/E8/S6/B1/S13/O19), 7, 2)) = ())]/self::U31[not(boolean(count(subsequence(tail(subsequence(. = <A>2</A>, 48)), 44))))]/self::*[boolean(math:cos(count(.)) div 2.1) and boolean(./ancestor-or-self::*/(A11/H11,J8/L4))]/ancestor-or-self::*[(count(. ! .) = 934794799) != true() or (boolean(head(subsequence(./descendant-or-self::F9, 39))) and boolean(J5/P17/C19))]/(C7,U8,/E8/S6/B1/S13/U31)'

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
