#!/usr/bin/env python3
"""Compare a predict.sh result file against a trajectory labels.jsonl.

Usage:
    python3 check_labels.py --labels /tmp/traj/labels.jsonl --results /tmp/final_pool.jsonl
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    args = parser.parse_args()

    labels = {}
    for line in args.labels.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        labels[record["sha256"]] = record["verdict"]

    rows = [json.loads(line) for line in args.results.read_text(encoding="utf-8").splitlines() if line.strip()]
    counts = collections.Counter(row["verdict"] for row in rows)
    matched = mismatched = unknown = 0
    mismatches = []
    for row in rows:
        digest = row["candidate_sha256"]
        if digest not in labels:
            unknown += 1
            continue
        if labels[digest] == row["verdict"]:
            matched += 1
        else:
            mismatched += 1
            if len(mismatches) < 20:
                mismatches.append({"sha256": digest, "recorded": labels[digest],
                                   "observed": row["verdict"]})

    print(f"results: {len(rows)}  {dict(counts)}")
    print(f"matched={matched} mismatched={mismatched} unknown={unknown}")
    for item in mismatches:
        print(f"  MISMATCH {item['sha256'][:12]} recorded={item['recorded']} observed={item['observed']}")
    return 1 if mismatched else 0


if __name__ == "__main__":
    raise SystemExit(main())
