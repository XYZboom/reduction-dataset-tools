#!/usr/bin/env python3
"""Regenerate every dataset entry from its upstream benchmark directory.

For each entry this writes

* ``input/small.c``  -- the upstream seed program, byte for byte
* ``predict.sh``     -- the entry's entry point: the generic driver plus the
                        upstream oracle script (``r.sh``) embedded verbatim
* ``metadata.json``  -- image, provenance and the oracle's upstream hash
* ``docker/Dockerfile.<entry>`` -- the image recipe for this entry

The template lives in ``templates/predict.sh.tmpl`` next to this script: the
dataset repository itself only carries what a user needs.

Usage:
    python3 generate_entries.py --base-image <image> [--entry clang-18556]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent
DATASET_ROOT = Path(os.environ["DATASET_ROOT"])
UPSTREAM = Path(os.environ["UPSTREAM_BENCHMARK"])
TEMPLATE = TOOLS_ROOT / "templates" / "predict.sh.tmpl"
ORACLE_DIR = TOOLS_ROOT / "oracles"
SIGNATURES = ORACLE_DIR / "signatures.json"
CONTROL_CHECKS = ORACLE_DIR / "control_checks.json"
ENTRY_SOURCES = TOOLS_ROOT / "entry_sources.json"

DOCKERFILE = """\
# Oracle image for {entry_id}
#
# Build:
#     docker build -t {image} -f docker/Dockerfile.{entry_id} .
#
# The toolchains this entry's oracle calls are already in the shared
# toolchain image: {compilers}.
#
FROM {base_image}

LABEL program-reduction.entry="{entry_id}"

# The oracle script is copied into the container at run time; nothing else is
# needed inside the image.
WORKDIR /results
ENTRYPOINT ["/bin/bash"]
"""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def docker_image_id(image: str) -> str | None:
    out = subprocess.run(
        ["docker", "image", "inspect", image, "--format", "{{.Id}}"],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def compilers_of(oracle: str) -> list[str]:
    """The compilers the oracle script calls, in order of first appearance."""
    found: list[str] = []
    for token in oracle.replace('"', ' ').replace("'", ' ').split():
        for prefix in ("clang-", "gcc-", "clang", "gcc", "ccomp"):
            if token.startswith(prefix) and re_version(token) and token not in found:
                found.append(token)
                break
    return found


def re_version(token: str) -> bool:
    return any(ch.isdigit() for ch in token)


def entry_dirs() -> list[Path]:
    out = []
    for compiler_dir in sorted((DATASET_ROOT / "datasets").iterdir()):
        if not compiler_dir.is_dir():
            continue
        for entry_dir in sorted(compiler_dir.iterdir()):
            if (entry_dir / "metadata.json").is_file():
                out.append(entry_dir)
    return out


def render(entry_id: str, oracle: str, image: str, upstream_path: str | None = None) -> str:
    body = oracle.rstrip("\n")
    template = TEMPLATE.read_text(encoding="utf-8")
    return (template
            .replace("{{ENTRY_ID}}", entry_id)
            .replace("{{ORACLE_UPSTREAM_PATH}}", upstream_path or f"benchmark/{entry_id}/r.sh")
            .replace("{{ORACLE_SHA256}}", hashlib.sha256(oracle.encode()).hexdigest())
            .replace("{{CANDIDATE_NAME}}", "small.c")
            .replace("{{ORACLE_BODY}}", body)
            .replace("{{IMAGE}}", image))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-image", default="cnsun/perses:perses_part_54_name_clang_trunk")
    parser.add_argument("--family-images", default="",
                        help="per-compiler-family toolchain images, e.g. "
                             "clang=program-reduction/toolchain-clang:latest,gcc=...")
    parser.add_argument("--compiler", default=None,
                        help="only regenerate the entries of this compiler family "
                             "(default: every family in the dataset)")
    parser.add_argument("--entry", action="append", default=None)
    parser.add_argument("--no-dockerfile", action="store_true",
                        help="do not (re)write the per-entry image recipe")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    family_images: dict[str, str] = {}
    for item in args.family_images.split(","):
        if not item.strip():
            continue
        key, _, value = item.partition("=")
        family_images[key.strip()] = value.strip()

    signatures = json.loads(SIGNATURES.read_text(encoding="utf-8")) if SIGNATURES.is_file() else {}
    controls = json.loads(CONTROL_CHECKS.read_text(encoding="utf-8")) if CONTROL_CHECKS.is_file() else {}
    entry_sources = json.loads(ENTRY_SOURCES.read_text(encoding="utf-8")) if ENTRY_SOURCES.is_file() else {}
    entries = entry_dirs()
    if args.entry:
        wanted = set(args.entry)
        entries = [e for e in entries if e.name in wanted]
    if args.compiler:
        entries = [e for e in entries if e.parent.name == args.compiler]

    for entry_dir in entries:
        entry_id = entry_dir.name
        upstream_dir = UPSTREAM / entry_id
        override = entry_sources.get(entry_id, {})
        oracle_path = UPSTREAM / override["upstream_rsh"] if override.get("upstream_rsh") else upstream_dir / "r.sh"
        seed_path = TOOLS_ROOT / override["seed"] if override.get("seed") else upstream_dir / "small.c"
        if not oracle_path.is_file() or not seed_path.is_file():
            print(f"[skip] {entry_id}: no upstream r.sh/small.c in {upstream_dir}")
            continue

        upstream_oracle = oracle_path.read_text(encoding="utf-8")
        # The entry's oracle is the parallel-scheduled rewrite of the upstream
        # script (tools/oracles/<entry>.oracle.sh).  Until that file exists the
        # upstream script is used verbatim, and the entry is marked as such.
        parallel_path = ORACLE_DIR / f"{entry_id}.oracle.sh"
        signature = signatures.get(entry_id)
        control = controls.get(entry_id)
        if parallel_path.is_file():
            oracle = parallel_path.read_text(encoding="utf-8")
            parts = []
            if signature:
                parts.append("signature")
            if control:
                parts.append("control")
            if override.get("oracle_source"):
                scheduling = "parallel" + ("+" + "+".join(parts) if parts else "")
                oracle_source = override["oracle_source"]
            elif parts:
                scheduling = "parallel+" + "+".join(parts)
                extra = []
                if signature:
                    extra.append("a bug-specific diagnostic signature")
                if control:
                    extra.append("bug-specific control checks")
                oracle_source = (
                    f"parallel-scheduled rewrite of benchmark/{entry_id}/r.sh with "
                    + " and ".join(extra)
                    + " (producer-side)"
                )
            else:
                scheduling = "parallel"
                oracle_source = f"parallel-scheduled rewrite of benchmark/{entry_id}/r.sh (producer-side)"
        else:
            oracle = upstream_oracle
            scheduling = "serial-upstream"
            oracle_source = f"benchmark/{entry_id}/r.sh"
            print(f"[warn] {entry_id}: no parallel oracle yet, using the upstream script")

        seed_sha = sha256_file(seed_path)
        family = args.compiler or entry_dir.parent.name
        family_image = family_images.get(family, args.base_image)
        image = family_image

        # 1. seed program, byte for byte upstream
        (entry_dir / "input").mkdir(exist_ok=True)
        shutil.copy2(seed_path, entry_dir / "input" / "small.c")

        # 2. entry point
        script = entry_dir / "predict.sh"
        script.write_text(render(entry_id, oracle, image, override.get("upstream_path")), encoding="utf-8")
        script.chmod(0o755)

        # 3. metadata
        meta_path = entry_dir / "metadata.json"
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        metadata["entry_id"] = entry_id
        metadata["image"] = image
        image_id = docker_image_id(image)
        if image_id and not metadata.get("image_id"):
            metadata["image_id"] = image_id
        metadata["oracle"] = {
            "canonical": "predict.sh",
            "canonical_sha256": sha256_file(script),
            "scheduling": scheduling,
            "source": oracle_source,
            "upstream_path": override.get("upstream_path", f"benchmark/{entry_id}/r.sh"),
            "upstream_sha256": sha256_file(oracle_path),
            "upstream_note": override.get(
                "upstream_note",
                "the upstream oracle script of this bug is the base; its independent "
                "compile stages are scheduled concurrently"
                + (", and a bug-specific diagnostic signature is additionally required"
                   if signature else "")
                + (", and bug-specific control checks are additionally required"
                   if control else ""),
            ),
            "exit_codes": {
                "0": "interesting: candidate still reproduces the defect",
                "1": "rejected: candidate does not reproduce the defect",
                "125": "infrastructure failure: harness or container problem",
            },
            "variants": [],
        }
        if signature:
            metadata["oracle"]["defect_signature"] = signature["defect_signature"]
            metadata["oracle"]["signature_tier"] = signature["signature_tier"]
        if control:
            metadata["oracle"]["control_checks"] = control["control_checks"]
            metadata["oracle"]["control_evidence"] = control["evidence"]
        metadata["input"] = {
            "directory": "input",
            "files": ["input/small.c"],
            "sha256": {"input/small.c": seed_sha},
            "note": override.get("input_note", "the upstream seed program, byte for byte"),
        }
        metadata["source"] = override.get("source", {
            "repo": "https://github.com/XYZboom/perses",
            "path": f"benchmark/{entry_id}",
            "notes": "seed program and oracle imported from the upstream perses benchmark",
        })
        family = args.compiler or entry_dir.parent.name
        metadata["image_build"] = {
            "dockerfile": f"docker/Dockerfile.toolchain-{family}",
            "base_image": "program-reduction/runtime:14.04",
            "build_script": "docker/build-all.sh",
            "note": "shared toolchain image; entries with the same environment use it directly",
        }
        metadata["scripts"] = {
            "predict.sh": "the single entry point: judges a candidate and exits 0 (still reproduces) or 1 (rejected)",
        }
        # The files the dataset contract covers, with their hashes.
        metadata["files"] = {
            "predict.sh": sha256_file(script),
            "input/small.c": seed_sha,
        }
        meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

        if args.dry_run:
            print(f"[dry] {entry_id}: oracle {sha256_file(oracle_path)[:12]} seed {seed_sha[:12]}")
        else:
            compilers = compilers_of(oracle)
            print(f"[ok] {entry_id}: seed {seed_sha[:12]} oracle {sha256_file(oracle_path)[:12]} "
                  f"compilers={','.join(compilers)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
