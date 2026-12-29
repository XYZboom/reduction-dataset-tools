#!/usr/bin/env python3
"""Check that every dataset entry reproduces its own defect *through the dataset*.

For each entry the entry's own ``predict.sh`` is run on the entry's seed
program.  The contract is:

    exit 0   the seed still reproduces the defect (the entry is usable)
    exit 1   the seed does not reproduce the defect (the entry is broken)
    exit 125 the check could not be carried out (image missing, harness problem)

The seed file is the one the entry's metadata names: ``input/small.c`` for the
C entries, ``input/mutant.rs`` for the Rust ones, ``input/input.xml`` for the
XML ones.

Usage:
    python3 check_entries.py [--jobs 8]
"""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import os
import subprocess
import time
from pathlib import Path

DATASET_ROOT = Path(os.environ["DATASET_ROOT"])


def entry_dirs() -> list[Path]:
    out = []
    for compiler_dir in sorted((DATASET_ROOT / "datasets").iterdir()):
        if not compiler_dir.is_dir():
            continue
        for entry_dir in sorted(compiler_dir.iterdir()):
            if (entry_dir / "metadata.json").is_file():
                out.append(entry_dir)
    return out


def seed_of(entry_dir: Path) -> Path | None:
    """A seed path for the entry: its sole reduction target when single-file.

    Multi-target entries have no primary file and are checked by running
    predict.sh without arguments (the full input tree).
    """
    meta = json.loads((entry_dir / "metadata.json").read_text(encoding="utf-8"))
    targets = meta.get("input", {}).get("reduction_targets", [])
    if len(targets) == 1:
        return entry_dir / targets[0]
    return None


def check(entry_dir: Path, image: str | None, timeout: int) -> dict:
    entry_id = entry_dir.name
    seed = seed_of(entry_dir)

    env = dict(os.environ)
    if image:
        env["PREDICT_IMAGE"] = image
    env["PREDICT_TIMEOUT"] = str(timeout)

    start = time.monotonic()
    try:
        argv = ["./predict.sh"]
        if seed is not None:
            if not seed.is_file():
                return {"entry": entry_id, "verdict": "no_seed", "exit_code": None, "seconds": 0.0}
            argv.append(str(seed.relative_to(entry_dir)))
        proc = subprocess.run(
            argv,
            cwd=entry_dir, env=env, capture_output=True, text=True, timeout=timeout + 60,
        )
    except subprocess.TimeoutExpired:
        return {"entry": entry_id, "verdict": "timeout", "exit_code": None,
                "seconds": round(time.monotonic() - start, 2)}

    elapsed = round(time.monotonic() - start, 2)
    verdict = {0: "reproduced", 1: "not_reproduced"}.get(proc.returncode, "error")
    record = {"entry": entry_id, "verdict": verdict, "exit_code": proc.returncode,
              "seconds": elapsed}
    if verdict == "error":
        record["stdout"] = (proc.stdout or "")[-600:]
        record["stderr"] = (proc.stderr or "")[-600:]
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default=None,
                        help="override the image (default: the one in the entry metadata)")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--entry", action="append", default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    entries = entry_dirs()
    if args.entry:
        wanted = set(args.entry)
        entries = [e for e in entries if e.name in wanted]

    results = []
    with futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = [pool.submit(check, e, args.image, args.timeout) for e in entries]
        for job in futures.as_completed(jobs):
            record = job.result()
            results.append(record)
            print(f"[{record['verdict']:>16}] {record['entry']:<22} "
                  f"exit={record['exit_code']} {record['seconds']}s", flush=True)

    results.sort(key=lambda r: r["entry"])
    ok = [r for r in results if r["verdict"] == "reproduced"]
    bad = [r for r in results if r["verdict"] != "reproduced"]
    print(f"\nreproduced {len(ok)}/{len(results)}")
    for r in bad:
        print(f"  NOT REPRODUCED: {r['entry']} -> {r['verdict']} exit={r['exit_code']}")
        if "stderr" in r:
            print("    stderr:", r["stderr"].replace("\n", "\n    "))

    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
