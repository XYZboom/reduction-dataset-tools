#!/usr/bin/env python3
"""Regenerate the Rust and XML dataset entries from their upstream directories.

The upstream Perses benchmark has one directory per bug:

    benchmark/rust-<bug-id>/{r.sh,mutant.rs}
    benchmark/xml/xml-<version>-<n>/{r.sh,input.xml}

The Rust entries call ``rustup``, the XML entries call ``java`` with the jars
of ``$XML_JAR_DIR``, so the two families need a different seed file name and
a different toolchain image.  This script writes, for every entry:

* ``input/<seed>``      -- the upstream seed program, byte for byte
* ``predict.sh``        -- the generic driver plus the parallel oracle
* ``metadata.json``     -- image, provenance and the oracle's upstream hash
* ``docker/Dockerfile.<entry>`` -- the image recipe for this entry

The driver template lives in ``templates/predict.sh.tmpl`` next to this
script: the dataset repository itself only carries what a user needs.

Usage:
    python3 scripts/gen_rust_xml_entries.py --family rust
    python3 scripts/gen_rust_xml_entries.py --family xml
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent.parent
DATASET_ROOT = Path(os.environ["DATASET_ROOT"])
UPSTREAM = Path(os.environ["UPSTREAM_BENCHMARK"])
TEMPLATE = TOOLS_ROOT / "templates" / "predict.sh.tmpl"
ORACLE_DIR = TOOLS_ROOT / "oracles"

# The seed file of each family, the directory of the upstream benchmark it
# comes from, and the toolchain image of the family.
FAMILIES = {
    "rust": {
        "seed": "mutant.rs",
        "upstream": "rust",
        "image": "program-reduction/toolchain-rust:latest",
        "language": "rust",
        "defect_class": "compiler-ice",
    },
    "xml": {
        "seed": "input.xml",
        "upstream": "xml",
        "image": "program-reduction/toolchain-xml:latest",
        "language": "xml",
        "defect_class": "wrong-result",
    },
}

# The nightly that is the default toolchain of a Rust entry.  The entries
# whose oracle calls the bare `rustc` need the exact nightly their bug report
# names; the others never call it.
RUST_DEFAULT_TOOLCHAIN = {
    "rust-70746": "nightly-2020-10-21",
    "rust-77993": "nightly-2020-10-21",
    "rust-78336": "nightly-2020-10-20",
    "rust-78622": "nightly-2020-10-24",
}

DOCKERFILE = """\
# Oracle image for {entry_id}
#
# Build:
#     docker build -t {image} -f docker/Dockerfile.{entry_id} .
#
# The toolchain this entry's oracle calls is already in the shared toolchain
# image: {toolchain}
#
FROM {base_image}

LABEL program-reduction.entry="{entry_id}"
{extra}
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


def render(entry_id: str, oracle: str, image: str, candidate_name: str) -> str:
    body = oracle.rstrip("\n")
    template = TEMPLATE.read_text(encoding="utf-8")
    return (template
            .replace("{{ENTRY_ID}}", entry_id)
            .replace("{{ORACLE_UPSTREAM_PATH}}", f"benchmark/{entry_id}/r.sh")
            .replace("{{ORACLE_SHA256}}", hashlib.sha256(oracle.encode()).hexdigest())
            .replace("{{ORACLE_BODY}}", body)
            .replace("{{CANDIDATE_NAME}}", candidate_name)
            .replace("{{IMAGE}}", image))


def upstream_entries(family: str) -> list[str]:
    spec = FAMILIES[family]
    root = UPSTREAM / spec["upstream"]
    if family == "rust":
        # The Rust entries are directories of the benchmark root itself.
        return sorted(p.name for p in UPSTREAM.glob("rust-*") if p.is_dir())
    return sorted(p.name for p in root.glob("xml-*") if p.is_dir())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", required=True, choices=sorted(FAMILIES))
    parser.add_argument("--entry", action="append", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    spec = FAMILIES[args.family]
    seed_name = spec["seed"]
    family_image = spec["image"]

    entries = upstream_entries(args.family)
    if args.entry:
        wanted = set(args.entry)
        entries = [e for e in entries if e in wanted]

    for entry_id in entries:
        upstream_dir = (UPSTREAM / entry_id if args.family == "rust"
                        else UPSTREAM / spec["upstream"] / entry_id)
        oracle_path = upstream_dir / "r.sh"
        seed_path = upstream_dir / seed_name
        if not oracle_path.is_file() or not seed_path.is_file():
            print(f"[skip] {entry_id}: no upstream r.sh/{seed_name}")
            continue

        parallel_path = ORACLE_DIR / f"{entry_id}.oracle.sh"
        if not parallel_path.is_file():
            print(f"[skip] {entry_id}: no parallel oracle yet")
            continue

        oracle = parallel_path.read_text(encoding="utf-8")
        seed_sha = sha256_file(seed_path)
        image = f"program-reduction/{entry_id}:latest"

        entry_dir = DATASET_ROOT / "datasets" / args.family / entry_id
        (entry_dir / "input").mkdir(parents=True, exist_ok=True)
        shutil.copy2(seed_path, entry_dir / "input" / seed_name)

        script = entry_dir / "predict.sh"
        script.write_text(render(entry_id, oracle, image, seed_name), encoding="utf-8")
        script.chmod(0o755)

        for template_name, target_name in (
            ("docker-up.sh.tmpl", "docker-up.sh"),
            ("docker-down.sh.tmpl", "docker-down.sh"),
        ):
            target = entry_dir / target_name
            target.write_text((TOOLS_ROOT / "templates" / template_name).read_text(encoding="utf-8"),
                              encoding="utf-8")
            target.chmod(0o755)

        # The image recipe.  A Rust entry whose oracle calls the bare `rustc`
        # needs that nightly first in the PATH; the family image carries every
        # nightly, so the entry image only names the one.
        extra = ""
        if args.family == "rust":
            default = RUST_DEFAULT_TOOLCHAIN.get(entry_id)
            if default:
                extra = (f'\n# The nightly the oracle of this bug calls as the bare `rustc`.\n'
                         f'ENV PATH="/opt/rust/{default}/bin:${{PATH}}"\n')
        toolchain = "the Rust toolchains" if args.family == "rust" else "the Java runtime and the XML jars"
        (DATASET_ROOT / "docker").mkdir(exist_ok=True)
        (DATASET_ROOT / "docker" / f"Dockerfile.{entry_id}").write_text(
            DOCKERFILE.format(entry_id=entry_id, image=image,
                               base_image=family_image, toolchain=toolchain,
                               extra=extra),
            encoding="utf-8")

        meta_path = entry_dir / "metadata.json"
        metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        metadata["entry_id"] = entry_id
        metadata["compiler"] = args.family
        metadata["bug_id"] = entry_id.split("-", 1)[1]
        metadata["language"] = spec["language"]
        metadata["defect_class"] = spec["defect_class"]
        metadata["image"] = image
        image_id = docker_image_id(image)
        if image_id:
            metadata["image_id"] = image_id
        metadata["oracle"] = {
            "canonical": "predict.sh",
            "canonical_sha256": sha256_file(script),
            "scheduling": "parallel",
            "source": f"tools/oracles/{entry_id}.oracle.sh",
            "upstream_path": f"benchmark/{spec['upstream']}/{entry_id}/r.sh",
            "upstream_sha256": sha256_file(oracle_path),
            "upstream_note": "the upstream oracle script of this bug, with its independent "
                             "stages scheduled concurrently; the checks and their "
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
            "files": [f"input/{seed_name}"],
            "sha256": {f"input/{seed_name}": seed_sha},
            "note": "the upstream seed program, byte for byte",
        }
        metadata["source"] = {
            "repo": "https://github.com/XYZboom/perses",
            "path": f"benchmark/{spec['upstream']}/{entry_id}",
            "notes": "seed program and oracle imported from the upstream perses benchmark",
        }
        metadata["image_build"] = {
            "dockerfile": f"docker/Dockerfile.{entry_id}",
            "base_image": family_image,
            "build_script": "docker/build-rust-xml.sh",
            "note": "the toolchain image already ships every toolchain this entry's oracle calls",
        }
        metadata["scripts"] = {
            "predict.sh": "the single entry point: judges a candidate and exits 0 (still reproduces) or 1 (rejected)",
            "docker-up.sh": "pre-start the containers predict.sh reuses",
            "docker-down.sh": "stop those containers again",
        }
        metadata["files"] = {
            "predict.sh": sha256_file(script),
            "docker-up.sh": sha256_file(entry_dir / "docker-up.sh"),
            "docker-down.sh": sha256_file(entry_dir / "docker-down.sh"),
            f"input/{seed_name}": seed_sha,
        }
        meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

        if args.dry_run:
            print(f"[dry] {entry_id}: seed {seed_sha[:12]}")
        else:
            print(f"[ok] {entry_id}: seed {seed_sha[:12]} oracle {sha256_file(oracle_path)[:12]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
