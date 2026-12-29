#!/usr/bin/env python3
"""Repair recorded-hash mismatches that are exactly LF -> CRLF line endings.

A file whose bytes are LF-normalized but whose recorded sha256 equals the
CRLF form was originally stored with CRLF and normalized by git
(core.autocrlf=input) because .gitattributes did not cover nested input paths.
Restoring CRLF makes the bytes match both metadata.json and vendored
.cargo-checksum.json entries.

Usage: repair_input_line_endings.py <dataset-root> [--apply]
"""
from __future__ import annotations
import argparse, hashlib, json, os, sys
from pathlib import Path


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    root = Path(args.root)
    fixed = []
    unexplained = []
    for meta_path in sorted(root.glob("datasets/*/*/metadata.json")):
        entry = meta_path.parent
        meta = json.loads(meta_path.read_text())
        for rel, expected in meta.get("files", {}).items():
            p = entry / rel
            if not p.is_file():
                continue
            b = p.read_bytes()
            if sha(b) == expected:
                continue
            crlf = b.replace(b"\n", b"\r\n")
            if sha(crlf) == expected:
                fixed.append(str(p.relative_to(root)))
                if args.apply:
                    p.write_bytes(crlf)
            else:
                unexplained.append((str(p.relative_to(root)), expected, sha(b)))
    print(f"crlf-repairable: {len(fixed)}")
    if not args.apply:
        print("dry-run; rerun with --apply")
    for item in fixed[:20]:
        print("  ", item)
    if len(fixed) > 20:
        print(f"  ... {len(fixed) - 20} more")
    print(f"unexplained: {len(unexplained)}")
    for item in unexplained:
        print("  ", item)
    return 0


if __name__ == "__main__":
    sys.exit(main())
