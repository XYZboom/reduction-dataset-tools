#!/usr/bin/env python3
"""Generate the CLF-IR entries of the dataset.

The CLF-IR entries share one pinned toolchain image (CLF v0.2.0 plus the
cross-language fuzzer's IR printer and compilers) and one oracle per entry: a
signature-matching check of the recorded defect.  The manifest
``scripts/clf_entries.json`` lists the entries, their seeds in the CLF-IR data
and their defect signatures.

Usage:
    DATASET_ROOT=... CLF_IR_DIR=... python3 scripts/gen_clf_entries.py [--entry ID]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent.parent
DATASET_ROOT = Path(os.environ["DATASET_ROOT"])
CLF_IR_DIR = Path(os.environ["CLF_IR_DIR"])
MANIFEST = TOOLS_ROOT / "scripts" / "clf_entries.json"

CANDIDATE_NAME = "candidate.json"
BASE_IMAGE = "program-reduction/toolchain-clf:latest"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shq(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def docker_image_id(image: str) -> str | None:
    try:
        out = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                             capture_output=True, text=True, check=False)
    except OSError:
        return None
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None


def render_oracle(entry: dict) -> str:
    tmpl = (TOOLS_ROOT / "templates" / "oracle-clf.sh.tmpl").read_text(encoding="utf-8")
    tokens = "\n".join("  " + shq(t) for t in entry["signature"])
    return (tmpl
            .replace("{{ENTRY_ID}}", entry["entry_id"])
            .replace("{{FAMILY}}", entry["family"])
            .replace("{{PRINT_LANG}}", entry["print_language"])
            .replace("{{SIGNATURE_TOKENS}}", tokens)
            .replace("{{KOTLIN_LANG_VERSION}}", entry.get("kotlin_language_version", "")))


def render_predict(entry: dict, oracle_body: str) -> str:
    tmpl = (TOOLS_ROOT / "templates" / "predict-clf.sh.tmpl").read_text(encoding="utf-8")
    return (tmpl
            .replace("{{ENTRY_ID}}", entry["entry_id"])
            .replace("{{CANDIDATE_NAME}}", CANDIDATE_NAME)
            .replace("{{ORACLE_BODY}}", oracle_body.rstrip("\n")))


def render_dockerfile(entry: dict) -> str:
    return f"""# Oracle image for {entry['entry_id']}
#
# Build:
#     docker build -t program-reduction/{entry['entry_id']}:latest \\
#         -f docker/Dockerfile.{entry['entry_id']} .
#
# The CLF toolchain image already ships the IR printer and the compilers this
# entry's oracle calls.
#
FROM {BASE_IMAGE}

LABEL program-reduction.entry="{entry['entry_id']}"

WORKDIR /results
ENTRYPOINT ["/bin/bash"]
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", action="append", default=None)
    args = parser.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    clf_version = manifest["clf_version"]
    clf_commit = manifest["clf_commit"]
    data_repo = manifest["data_repo"]
    data_head = manifest["data_head"]

    entries = manifest["entries"]
    if args.entry:
        wanted = set(args.entry)
        entries = [e for e in entries if e["entry_id"] in wanted]

    for entry in entries:
        entry_id = entry["entry_id"]
        entry_dir = DATASET_ROOT / "datasets" / entry["compiler"] / entry_id
        (entry_dir / "input").mkdir(parents=True, exist_ok=True)

        seed_src = CLF_IR_DIR / entry["source_path"]
        if not seed_src.is_file():
            print(f"[skip] {entry_id}: missing seed {seed_src}")
            continue
        seed_dst = entry_dir / "input" / "program.json"
        seed_dst.write_bytes(seed_src.read_bytes())

        oracle_body = render_oracle(entry)
        script = entry_dir / "predict.sh"
        script.write_text(render_predict(entry, oracle_body), encoding="utf-8")
        script.chmod(0o755)

        for template_name, target_name in (("docker-up.sh.tmpl", "docker-up.sh"),
                                           ("docker-down.sh.tmpl", "docker-down.sh")):
            target = entry_dir / target_name
            target.write_text((TOOLS_ROOT / "templates" / template_name).read_text(encoding="utf-8"),
                              encoding="utf-8")
            target.chmod(0o755)

        dockerfile = DATASET_ROOT / "docker" / f"Dockerfile.{entry_id}"
        dockerfile.write_text(render_dockerfile(entry), encoding="utf-8")

        image = f"program-reduction/{entry_id}:latest"
        image_id = docker_image_id(image) or ("sha256:" + "0" * 64)
        metadata = {
            "entry_id": entry_id,
            "compiler": entry["compiler"],
            "bug_id": entry["bug_id"],
            "language": "ir",
            "defect_class": "compiler-ice",
            "image": image,
            "image_id": image_id,
            "image_build": {
                "dockerfile": f"docker/Dockerfile.{entry_id}",
                "base_image": BASE_IMAGE,
                "build_script": "docker/build-all.sh",
                "note": "the CLF toolchain image ships the pinned IR printer and the compilers of the CLF entries",
            },
            "source": {
                "repo": data_repo,
                "path": entry["source_path"],
                "git_head": data_head,
                "notes": f"the CLF-IR trigger program of {entry['upstream_id']} (CLF {clf_version})",
            },
            "entry_point": "predict.sh",
            "input": {
                "directory": "input",
                "files": ["input/program.json"],
                "sha256": {"input/program.json": sha256_file(seed_dst)},
                "note": "the CLF IR trigger program (JSON), byte for byte from the source path",
            },
            "scripts": {
                "predict.sh": "the single entry point: judges a candidate and exits 0 (still reproduces) or 1 (rejected)",
                "docker-up.sh": "pre-start the containers predict.sh reuses",
                "docker-down.sh": "stop those containers again",
            },
            "oracle": {
                "canonical": "predict.sh",
                "canonical_sha256": sha256_file(script),
                "scheduling": "signature-check",
                "exit_codes": {
                    "0": "interesting: candidate still reproduces the recorded defect signature",
                    "1": "rejected: candidate does not reproduce the defect or is not a valid IR program",
                    "125": "infrastructure failure: harness or container problem",
                },
                "variants": [],
            },
            "clf": {
                "version": clf_version,
                "commit": clf_commit,
                "runner": entry["runner"],
                "target": entry["target"],
                "print_language": entry["print_language"],
                "kotlin_language_version": entry.get("kotlin_language_version"),
                "upstream_bug": entry["upstream_id"],
                "defect_signature": entry["signature"],
            },
            "files": {
                "predict.sh": sha256_file(script),
                "docker-up.sh": sha256_file(entry_dir / "docker-up.sh"),
                "docker-down.sh": sha256_file(entry_dir / "docker-down.sh"),
                "input/program.json": sha256_file(seed_dst),
            },
        }
        (entry_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
                                                 encoding="utf-8")
        print(f"[ok] {entry_id}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
