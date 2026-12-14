#!/usr/bin/env bash
#
# check-parallel.sh -- check that several predict.sh processes of the same
# entry can judge candidates at the same time, and that they all reach the
# same verdict.
#
# This is the property of issue #1: the candidate directories have to be
# unique across processes, not only within one call.
#
# Usage:
#   ./check-parallel.sh <entry-dir> <candidate> [number-of-processes]
#
set -uo pipefail

ENTRY_DIR="$1"
CANDIDATE="$2"
COUNT="${3:-4}"

cd "$ENTRY_DIR" || exit 2

work=$(mktemp -d)
pids=()
for i in $(seq 1 "$COUNT"); do
  ( ./predict.sh "$CANDIDATE" > "$work/out.$i" 2>&1; echo "$?" > "$work/code.$i" ) &
  pids+=($!)
done

for pid in "${pids[@]}"; do
  wait "$pid"
done

echo "== 每个进程的 exit code:"
cat "$work"/code.* | sort | uniq -c

codes=$(cat "$work"/code.* | sort | uniq -c | tr -s ' ')
unique=$(echo "$codes" | wc -l)
value=$(cat "$work"/code.* | sort -u)

rm -rf "$work"

if [ "$unique" -eq 1 ] && [ "$value" = "0" ]; then
  echo "PASS: $COUNT 个并发进程全部判决 exit=0"
  exit 0
fi
echo "FAIL: 并发判决不一致（exit codes: $codes）"
exit 1
