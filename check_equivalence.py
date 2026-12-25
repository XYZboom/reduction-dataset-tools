#!/usr/bin/env python3
"""Seed/mutation regression check against upstream.

For every entry and for a set of candidate programs (the seed plus a few
deterministic mutations) the upstream oracle script and the entry's parallel
oracle are run in the oracle image.  This is a regression check on the seed and
its mutations, not a claim of global equivalence: entries with a diagnostic
signature intentionally reject candidates that the generic upstream oracle
would accept.

Upstream semantics: exit 0 = interesting, exit 1 = rejected.

Usage:
    python3 check_equivalence.py [--jobs 8] [--entry clang-22382] [--image ...]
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

TOOLS_ROOT = Path(__file__).resolve().parent
DATASET_ROOT = Path(os.environ["DATASET_ROOT"])
UPSTREAM = Path(os.environ["UPSTREAM_BENCHMARK"])
ORACLE_DIR = TOOLS_ROOT / "oracles"
ENTRY_SOURCES = TOOLS_ROOT / "entry_sources.json"


def entry_ids() -> list[str]:
    out = []
    for compiler_dir in sorted((DATASET_ROOT / "datasets").iterdir()):
        if not compiler_dir.is_dir():
            continue
        for entry_dir in sorted(compiler_dir.iterdir()):
            if (entry_dir / "metadata.json").is_file():
                out.append(entry_dir.name)
    return out


def mutants(seed: str, language: str = "c") -> dict[str, str]:
    """Deterministic candidate set: the seed plus a few mutations."""
    lines = seed.split("\n")
    out = {"seed": seed}
    if language == "rust":
        out["seed+comment"] = seed + "\n// harmless addition\n"
        out["truncated_half"] = "\n".join(lines[: max(1, len(lines) // 2)]) + "\n"
        out["tail_removed"] = "\n".join(lines[: max(1, len(lines) - 20)]) + "\n"
        broken = list(lines)
        if len(broken) > 3:
            broken[3] = "fn broken_symbol_xyz();"
        out["broken_line"] = "\n".join(broken) + "\n"
    elif language == "xml":
        out["seed+comment"] = seed.replace("?>", "?><!-- harmless addition -->\n", 1)
        out["truncated_half"] = "\n".join(lines[: max(1, len(lines) // 2)]) + "\n"
        out["tail_removed"] = "\n".join(lines[: max(1, len(lines) - 20)]) + "\n"
        broken = list(lines)
        if len(broken) > 3:
            broken[3] = "<broken id=\"9999\" />"
        out["broken_line"] = "\n".join(broken) + "\n"
    else:
        out["seed+comment"] = seed + "\n/* harmless addition */\n"
        out["truncated_half"] = "\n".join(lines[: max(1, len(lines) // 2)]) + "\n"
        out["tail_removed"] = "\n".join(lines[: max(1, len(lines) - 20)]) + "\n"
        broken = list(lines)
        if len(broken) > 3:
            broken[3] = "int broken_symbol_xyz;"
        out["broken_line"] = "\n".join(broken) + "\n"
    out["empty"] = ""
    return out


def run_oracle(workdir: Path, image: str, script_name: str, timeout: int) -> tuple[int | None, float]:
    cmd = [
        "docker", "run", "--rm", "--network", "none",
        "--cpus", "2", "--memory", "4g",
        "-v", f"{workdir}:/results", "-w", "/results",
        "--entrypoint", "/bin/bash", image,
        "-c", f"cd /results && bash {script_name}; echo EXITCODE=$?",
    ]
    start = time.monotonic()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, time.monotonic() - start
    code = None
    for line in reversed((proc.stdout or "").splitlines()):
        if line.startswith("EXITCODE="):
            code = int(line.split("=", 1)[1])
            break
    return code, time.monotonic() - start


def check_entry(entry_id: str, image: str, timeout: int) -> dict:
    entry_sources = json.loads(ENTRY_SOURCES.read_text(encoding="utf-8")) if ENTRY_SOURCES.is_file() else {}
    override = entry_sources.get(entry_id, {})
    if override.get("skip_equivalence"):
        return {"entry": entry_id, "verdict": "not_applicable", "mismatches": [],
                "reason": override.get("skip_equivalence_reason", "")}
    # The upstream layout of the families: the C entries are directories of the
    # benchmark root, the XML ones live in its xml subdirectory.
    family = entry_id.split("-", 1)[0]
    upstream_dir = (UPSTREAM / "xml" / entry_id if family == "xml"
                    else UPSTREAM / entry_id)
    upstream_script = upstream_dir / "r.sh"
    parallel_script = ORACLE_DIR / f"{entry_id}.oracle.sh"
    seed_name = {"rust": "mutant.rs", "xml": "input.xml"}.get(family, "small.c")
    language = family if family in ("rust", "xml") else "c"
    seed = (upstream_dir / seed_name).read_text(encoding="utf-8")

    if not parallel_script.is_file():
        return {"entry": entry_id, "verdict": "no_parallel_oracle", "mismatches": []}
    if not upstream_script.is_file():
        return {"entry": entry_id, "verdict": "no_upstream_oracle", "mismatches": []}

    mismatches = []
    times = {"upstream": 0.0, "parallel": 0.0}
    for name, program in mutants(seed, language).items():
        workdir = Path(tempfile.mkdtemp(prefix=f"equiv-{entry_id}-"))
        try:
            (workdir / seed_name).write_text(program, encoding="utf-8")
            shutil.copy2(upstream_script, workdir / "r_upstream.sh")
            shutil.copy2(parallel_script, workdir / "r_parallel.sh")
            os.chmod(workdir, 0o777)
            for f in workdir.iterdir():
                os.chmod(f, 0o666)

            up_code, up_t = run_oracle(workdir, image, "r_upstream.sh", timeout)
            par_code, par_t = run_oracle(workdir, image, "r_parallel.sh", timeout)
            times["upstream"] += up_t
            times["parallel"] += par_t
            if up_code != par_code:
                mismatches.append({"candidate": name, "upstream": up_code, "parallel": par_code})
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    return {
        "entry": entry_id,
        "verdict": "equivalent" if not mismatches else "divergent",
        "mismatches": mismatches,
        "upstream_seconds": round(times["upstream"], 2),
        "parallel_seconds": round(times["parallel"], 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default=None)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--entry", action="append", default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    entries = entry_ids()
    if args.entry:
        wanted = set(args.entry)
        entries = [e for e in entries if e in wanted]

    results = []
    with futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = []
        for entry_id in entries:
            image = args.image or f"program-reduction/{entry_id}:latest"
            jobs.append(pool.submit(check_entry, entry_id, image, args.timeout))
        for job in futures.as_completed(jobs):
            record = job.result()
            results.append(record)
            extra = ""
            if "upstream_seconds" in record:
                extra = (f" upstream={record['upstream_seconds']}s "
                         f"parallel={record['parallel_seconds']}s")
            print(f"[{record['verdict']:>18}] {record['entry']:<22}{extra}", flush=True)
            for m in record["mismatches"]:
                print(f"    mismatch: {m}", flush=True)

    results.sort(key=lambda r: r["entry"])
    ok = [r for r in results if r["verdict"] in ("equivalent", "not_applicable")]
    bad = [r for r in results if r["verdict"] not in ("equivalent", "not_applicable")]
    print(f"\nequivalent {len([r for r in results if r['verdict'] == 'equivalent'])}/{len(results)}")
    for r in results:
        if r["verdict"] == "not_applicable":
            print(f"  NOT APPLICABLE: {r['entry']} -> {r.get('reason', '')}")
    for r in bad:
        print(f"  NOT EQUIVALENT: {r['entry']} -> {r['verdict']} {r['mismatches']}")

    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
