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
DATASET_ROOT = Path(os.environ.get(
    "DATASET_ROOT", Path.home() / "Code" / "program-reduction-dataset"
))
UPSTREAM = Path(os.environ.get(
    "UPSTREAM_BENCHMARK", Path.home() / "Code" / "perses-semashrink" / "benchmark"
))
TEMPLATE = TOOLS_ROOT / "templates" / "predict.sh.tmpl"
ORACLE_DIR = TOOLS_ROOT / "oracles"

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


def render(entry_id: str, oracle: str, image: str) -> str:
    body = oracle.rstrip("\n")
    template = TEMPLATE.read_text(encoding="utf-8")
    return (template
            .replace("{{ENTRY_ID}}", entry_id)
            .replace("{{ORACLE_UPSTREAM_PATH}}", f"benchmark/{entry_id}/r.sh")
            .replace("{{ORACLE_SHA256}}", hashlib.sha256(oracle.encode()).hexdigest())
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

    entries = entry_dirs()
    if args.entry:
        wanted = set(args.entry)
        entries = [e for e in entries if e.name in wanted]
    if args.compiler:
        entries = [e for e in entries if e.parent.name == args.compiler]

    for entry_dir in entries:
        entry_id = entry_dir.name
        upstream_dir = UPSTREAM / entry_id
        oracle_path = upstream_dir / "r.sh"
        seed_path = upstream_dir / "small.c"
        if not oracle_path.is_file() or not seed_path.is_file():
            print(f"[skip] {entry_id}: no upstream r.sh/small.c in {upstream_dir}")
            continue

        upstream_oracle = oracle_path.read_text(encoding="utf-8")
        # The entry's oracle is the parallel-scheduled rewrite of the upstream
        # script (tools/oracles/<entry>.oracle.sh).  Until that file exists the
        # upstream script is used verbatim, and the entry is marked as such.
        parallel_path = ORACLE_DIR / f"{entry_id}.oracle.sh"
        if parallel_path.is_file():
            oracle = parallel_path.read_text(encoding="utf-8")
            scheduling = "parallel"
            oracle_source = f"tools/oracles/{entry_id}.oracle.sh"
        else:
            oracle = upstream_oracle
            scheduling = "serial-upstream"
            oracle_source = f"benchmark/{entry_id}/r.sh"
            print(f"[warn] {entry_id}: no parallel oracle yet, using the upstream script")

        seed_sha = sha256_file(seed_path)
        image = f"program-reduction/{entry_id}:latest"

        # 1. seed program, byte for byte upstream
        (entry_dir / "input").mkdir(exist_ok=True)
        shutil.copy2(seed_path, entry_dir / "input" / "small.c")

        # 2. entry point
        script = entry_dir / "predict.sh"
        script.write_text(render(entry_id, oracle, image), encoding="utf-8")
        script.chmod(0o755)

        # 2b. the container-pool helpers
        for template_name, target_name in (
            ("docker-up.sh.tmpl", "docker-up.sh"),
            ("docker-down.sh.tmpl", "docker-down.sh"),
        ):
            target = entry_dir / target_name
            target.write_text((TOOLS_ROOT / "templates" / template_name).read_text(encoding="utf-8"),
                              encoding="utf-8")
            target.chmod(0o755)

        # 3. metadata
        meta_path = entry_dir / "metadata.json"
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        metadata["entry_id"] = entry_id
        metadata["image"] = image
        image_id = docker_image_id(image)
        if image_id:
            metadata["image_id"] = image_id
        metadata["oracle"] = {
            "canonical": "predict.sh",
            "canonical_sha256": sha256_file(script),
            "scheduling": scheduling,
            "source": oracle_source,
            "upstream_path": f"benchmark/{entry_id}/r.sh",
            "upstream_sha256": sha256_file(oracle_path),
            "upstream_note": "the upstream oracle script of this bug, with its independent "
                             "compile stages scheduled concurrently; the checks and their "
                             "meaning are unchanged",
            "exit_codes": {
                "0": "interesting: candidate still reproduces the defect",
                "1": "rejected: candidate does not reproduce the defect",
                "125": "infrastructure failure: harness or container problem",
            },
            "variants": [],
        }
        metadata["input"] = {
            "directory": "input",
            "files": ["input/small.c"],
            "sha256": {"input/small.c": seed_sha},
            "note": "the upstream seed program, byte for byte",
        }
        metadata["source"] = {
            "repo": "https://github.com/XYZboom/perses",
            "path": f"benchmark/{entry_id}",
            "notes": "seed program and oracle imported from the upstream perses benchmark",
        }
        family = args.compiler or entry_dir.parent.name
        metadata["image_build"] = {
            "dockerfile": f"docker/Dockerfile.{entry_id}",
            "base_image": family_images.get(family, args.base_image),
            "build_script": "docker/build-all.sh",
            "note": "the toolchain image already ships every compiler this entry's oracle calls",
        }
        metadata["scripts"] = {
            "predict.sh": "the single entry point: judges a candidate and exits 0 (still reproduces) or 1 (rejected)",
            "docker-up.sh": "pre-start the containers predict.sh reuses",
            "docker-down.sh": "stop those containers again",
        }
        # The files the dataset contract covers, with their hashes.
        metadata["files"] = {
            "predict.sh": sha256_file(script),
            "docker-up.sh": sha256_file(entry_dir / "docker-up.sh"),
            "docker-down.sh": sha256_file(entry_dir / "docker-down.sh"),
            "input/small.c": seed_sha,
        }
        meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

        # 4. image recipe
        if not args.no_dockerfile:
            compilers = compilers_of(oracle)
            family_image = family_images.get(family, args.base_image)
            docker_dir = DATASET_ROOT / "docker"
            docker_dir.mkdir(exist_ok=True)
            (docker_dir / f"Dockerfile.{entry_id}").write_text(
                DOCKERFILE.format(entry_id=entry_id, image=image,
                                  base_image=family_image,
                                  compilers=", ".join(compilers) or "(none)"),
                encoding="utf-8")

        if args.dry_run:
            print(f"[dry] {entry_id}: oracle {sha256_file(oracle_path)[:12]} seed {seed_sha[:12]}")
        else:
            print(f"[ok] {entry_id}: seed {seed_sha[:12]} oracle {sha256_file(oracle_path)[:12]} "
                  f"compilers={','.join(compilers_of(oracle))}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
