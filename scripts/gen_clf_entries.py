#!/usr/bin/env python3
"""Generate the CLF-IR entries of the dataset.

Each bug entry has ONE property checker (oracle) and ONE shared base
environment image, and multiple reduced programs in input/.  The manifest
``scripts/clf_entries.json`` lists the entries, their reduced programs and
their checker specifications.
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


def signature_groups(checker: dict) -> list[list[str]]:
    if "primary" in checker:
        return checker["primary"]["signature_any"]
    return checker["signature_any"]


def render_signature_fn(checker: dict) -> str:
    groups = signature_groups(checker)
    lines = ["match_signature() {", '  local out="$1"']
    for group in groups:
        conds = [f"printf '%s' \"$out\" | grep -Eq -- {shq(p)}" for p in group]
        lines.append("  if " + " && ".join(conds) + "; then return 0; fi")
    lines += ["  return 1", "}"]
    return "\n".join(lines)


def render_oracle(entry: dict) -> str:
    tmpl = (TOOLS_ROOT / "templates" / "oracle-clf.sh.tmpl").read_text(encoding="utf-8")
    chk = entry["checker"]
    primary = chk.get("primary", {})
    other = chk.get("other", {})
    return (tmpl
            .replace("{{ENTRY_ID}}", entry["entry_id"])
            .replace("{{FAMILY}}", entry["family"])
            .replace("{{PRINT_LANG}}", entry["print_language"])
            .replace("{{KIND}}", chk["kind"])
            .replace("{{PRIMARY_LANG_VERSION}}", str(primary.get("kotlin_language_version", "")))
            .replace("{{OTHER_LANG_VERSION}}", str(other.get("kotlin_language_version", "")))
            .replace("{{EXPECT_OTHER_CLEAN}}", "1" if other.get("expect") == "clean" else "0")
            .replace("{{SIGNATURE_FN}}", render_signature_fn(chk)))


def render_predict(entry: dict, oracle_body: str) -> str:
    tmpl = (TOOLS_ROOT / "templates" / "predict-clf.sh.tmpl").read_text(encoding="utf-8")
    return (tmpl
            .replace("{{ENTRY_ID}}", entry["entry_id"])
            .replace("{{CANDIDATE_NAME}}", CANDIDATE_NAME)
            .replace("{{ORACLE_BODY}}", oracle_body.rstrip("\n")))


def render_dockerfile(entry: dict) -> str:
    return f"""# Base environment image shared by the CLF entries.
#
# Metadata.image of this entry points at {BASE_IMAGE}.
#
# The CLF toolchain image ships the pinned IR printer and the compilers this
# entry's checker calls.
FROM {BASE_IMAGE}

LABEL program-reduction.entry="{entry['entry_id']}"

WORKDIR /results
ENTRYPOINT ["/bin/bash"]
"""


def flatten_signatures(checker: dict) -> list[str]:
    out = []
    for g in signature_groups(checker):
        out.extend(g)
    return out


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

    base_image_id = docker_image_id(BASE_IMAGE) or ("sha256:" + "0" * 64)

    for entry in entries:
        entry_id = entry["entry_id"]
        entry_dir = DATASET_ROOT / "datasets" / entry["compiler"] / entry_id
        input_dir = entry_dir / "input"
        input_dir.mkdir(parents=True, exist_ok=True)

        prog_meta = []
        file_hashes = {}
        for idx, p in enumerate(entry["programs"], 1):
            src = CLF_IR_DIR / p["source_path"].removeprefix("CLF-IR/")
            if not src.is_file():
                print(f"[skip] {entry_id}: missing program {src}")
                continue
            name = "program.json" if idx == 1 else f"program_{idx:03d}.json"
            dst = input_dir / name
            dst.write_bytes(src.read_bytes())
            rel = f"input/{name}"
            h = sha256_file(dst)
            file_hashes[rel] = h
            prog_meta.append({
                "file": rel,
                "source_path": p["source_path"],
                "clf_ir_class": p.get("clf_ir_class"),
                "sha256": h,
            })

        checker = entry["checker"]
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

        primary = checker.get("primary", {})
        other = checker.get("other", {})
        source_dirs = sorted({str(Path(p["source_path"]).parent).replace("CLF-IR/", "") for p in prog_meta})
        metadata = {
            "entry_id": entry_id,
            "compiler": entry["compiler"],
            "bug_id": entry["bug_id"],
            "language": "ir",
            "defect_class": "compiler-ice",
            "image": BASE_IMAGE,
            "image_id": base_image_id,
            "image_build": {
                "dockerfile": f"docker/Dockerfile.{entry_id}",
                "base_image": BASE_IMAGE,
                "build_script": "docker/build-all.sh",
                "note": "one shared base environment image for all reduced programs of this bug",
            },
            "source": {
                "repo": data_repo,
                "path": "CLF-IR",
                "git_head": data_head,
                "notes": f"{len(prog_meta)} reduced programs of {entry['upstream_id']} "
                         f"(CLF {clf_version}); source dirs: {', '.join(source_dirs)}",
            },
            "entry_point": "predict.sh",
            "input": {
                "directory": "input",
                "files": [p["file"] for p in prog_meta],
                "sha256": {p["file"]: p["sha256"] for p in prog_meta},
                "programs": prog_meta,
                "note": "all reduced programs of this bug share the property checker and the base image",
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
                "kotlin_language_version": primary.get("kotlin_language_version"),
                "other_kotlin_language_version": other.get("kotlin_language_version"),
                "upstream_bug": entry["upstream_id"],
                "defect_signature": flatten_signatures(checker),
                "checker": checker,
            },
            "files": {
                "predict.sh": sha256_file(script),
                "docker-up.sh": sha256_file(entry_dir / "docker-up.sh"),
                "docker-down.sh": sha256_file(entry_dir / "docker-down.sh"),
                **file_hashes,
            },
        }
        (entry_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
                                                 encoding="utf-8")
        print(f"[ok] {entry_id}: {len(prog_meta)} programs")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
