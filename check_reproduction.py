#!/usr/bin/env python3
"""Check that every dataset entry reproduces its own defect.

For each entry the upstream oracle (``r.sh``) is run on the entry's seed
program (``small.c``) inside the oracle image.  Upstream semantics:

    exit 0   the candidate still reproduces the defect  (interesting)
    exit 1   the candidate does not reproduce the defect (rejected)
    other    the check could not be carried out

The check therefore passes when the oracle exits 0 on the seed program.

Usage:
    python3 check_reproduction.py --image <image> [--jobs 8] [--entry clang-18556]
"""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

DATASET_ROOT = Path(os.environ.get(
    "DATASET_ROOT", Path.home() / "Code" / "program-reduction-dataset"
))
UPSTREAM = Path(os.environ.get(
    "UPSTREAM_BENCHMARK", Path.home() / "Code" / "perses-semashrink" / "benchmark"
))


def entries() -> list[str]:
    out = []
    for compiler_dir in sorted((DATASET_ROOT / "datasets").iterdir()):
        if not compiler_dir.is_dir():
            continue
        for entry_dir in sorted(compiler_dir.iterdir()):
            if (entry_dir / "metadata.json").is_file():
                out.append(entry_dir.name)
    return out


def run_one(entry_id: str, image: str, timeout: int) -> dict:
    upstream_dir = UPSTREAM / entry_id
    rsh = upstream_dir / "r.sh"
    seed = upstream_dir / "small.c"
    if not rsh.is_file() or not seed.is_file():
        return {"entry": entry_id, "verdict": "no_upstream_oracle", "exit_code": None,
                "seconds": 0.0}

    workdir = Path(tempfile.mkdtemp(prefix=f"repro-{entry_id}-"))
    try:
        shutil.copy2(rsh, workdir / "r.sh")
        shutil.copy2(seed, workdir / "small.c")
        os.chmod(workdir, 0o777)
        for f in workdir.iterdir():
            os.chmod(f, 0o666)

        start = time.monotonic()
        cmd = [
            "docker", "run", "--rm", "--network", "none",
            "--cpus", "2", "--memory", "4g",
            "-v", f"{workdir}:/results",
            "-w", "/results", "--entrypoint", "/bin/bash",
            image, "-c", "cd /results && bash r.sh; echo EXITCODE=$?",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"entry": entry_id, "verdict": "timeout", "exit_code": None,
                    "seconds": time.monotonic() - start}
        elapsed = time.monotonic() - start
        code = None
        tail = (proc.stdout or "")[-4000:]
        for line in reversed(tail.splitlines()):
            if line.startswith("EXITCODE="):
                code = int(line.split("=", 1)[1])
                break
        verdict = {0: "reproduced", 1: "not_reproduced"}.get(code, "error")
        return {"entry": entry_id, "verdict": verdict, "exit_code": code,
                "seconds": round(elapsed, 2)}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="cnsun/perses:perses_part_54_name_clang_trunk")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--entry", action="append", default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    todo = args.entry or entries()
    results = []
    with futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = [pool.submit(run_one, e, args.image, args.timeout) for e in todo]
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

    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
