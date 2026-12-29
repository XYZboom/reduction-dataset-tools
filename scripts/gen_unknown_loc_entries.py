#!/usr/bin/env python3
"""Generate dataset entries for the verified unknown-location bug candidates.

Reads ~/Data/program-reduction-paper-data/unknown_loc_bench (verify/ + matrix.csv),
writes datasets/<compiler>/<entry_id>/ {input/<seed>, predict.sh, metadata.json}
into DATASET_ROOT.

Usage: DATASET_ROOT=~/Code/program-reduction-dataset python3 scripts/gen_unknown_loc_entries.py
"""
from __future__ import annotations

import csv, hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
DATASET = Path(os.environ["DATASET_ROOT"])
BENCH = Path(os.environ.get("UNKNOWN_LOC_BENCH",
                            os.path.expanduser("~/Data/program-reduction-paper-data/unknown_loc_bench")))
TEMPLATE = (TOOLS / "templates" / "predict.sh.tmpl").read_text()
MATRIX = Path(os.environ.get("UNKNOWN_LOC_MATRIX", str(BENCH / "matrix.csv")))
ONLY_CANDIDATES = {x for x in os.environ.get("ONLY_CANDIDATES", "").split(",") if x}

# candidates whose seed needs more than one file but which carry no seed_files list
MULTI_FILE = {"rust#144271", "go#83372", "checkerframework#7652", "checkerframework#193"}
# rows already present in the dataset
EXISTING = {"gcc-59903", "gcc-60116", "gcc-61383", "clang-22382", "clang-22704", "clang-23353"}

MAP = [
    ("$HOME/.cr/java/CheckerFramework", "/opt/cf"),
    ("${HOME}/.cr/java/CheckerFramework", "/opt/cf"),
    ("/home/xyzboom/.cr/java/CheckerFramework", "/opt/cf"),
    ("$HOME/.cr/kotlin/Official", "/opt/kotlin"),
    ("${HOME}/.cr/kotlin/Official", "/opt/kotlin"),
    ("/home/xyzboom/.cr/kotlin/Official", "/opt/kotlin"),
    ("$HOME/.cache/llvm-toolchains", "/opt/llvm"),
    ("/home/xyzboom/.cache/llvm-toolchains", "/opt/llvm"),
    ("/home/xyzboom/Programs/jdk8u40b25/java-se-8u40-ri", "/opt/jdk/jdk8u40b25"),
    ("/home/xyzboom/Programs/jdk17_b13", "/opt/jdk/jdk17_b13"),
    ("/home/xyzboom/Programs/jdk11_b0", "/opt/jdk/jdk-11.0.33.1+1"),
    ("/home/xyzboom/Programs/jdk9_0_4_b11", "/opt/jdk/jdk9_0_4_b11"),
    ("/home/xyzboom/Data/XLintEvalTools/jdk-toolchains/jdk-21.0.13.1+2", "/opt/jdk/jdk-21.0.13.1+2"),
    ("/home/xyzboom/Data/XLintEvalTools/jdk-toolchains/jdk-24.0.2+12", "/opt/jdk/jdk-24.0.2+12"),
    ("/home/xyzboom/Data/XLintEvalTools/jdk-toolchains/jdk-11.0.33.1+1", "/opt/jdk/jdk-11.0.33.1+1"),
    ("/tmp/ecj", "/opt/ecj"),
    ("/tmp/go-d695060f5be23f2dd86d21d861a292dc2d183cab", "/opt/go/go1.28-devel-d695"),
]

FAMILY_IMAGE = {
    "gcc": "program-reduction/toolchain-c-cpp:latest",
    "clang": "program-reduction/toolchain-c-cpp:latest",
    "rust": "program-reduction/toolchain-rustc-compilers:latest",
    "javac": "program-reduction/toolchain-jvm-compilers:latest",
    "ecj": "program-reduction/toolchain-jvm-compilers:latest",
    "checkerframework": "program-reduction/toolchain-jvm-compilers:latest",
    "kotlin": "program-reduction/toolchain-jvm-compilers:latest",
    "go": "program-reduction/toolchain-go:latest",
}
OLD_GCC_IMAGE = "program-reduction/toolchain-gcc:latest"
OLD_GCC_CANDIDATES = {"gcc-pr55993-ii", "gcc-pr58569-ii", "gcc-pr71848-ii"}

DEFECT = {"compile-crash": "compiler-ice", "compile-hang": "hang", "exec-crash": "crash",
          "wrong-code": "wrong-result", "diagnostic": "diagnostic", "reject-valid": "reject-valid",
          "accept-invalid": "accept-invalid"}
LANG = {"gcc": "c", "clang": "c", "rust": "rust", "javac": "java", "ecj": "java",
        "checkerframework": "java", "kotlin": "kotlin", "go": "go"}


SOURCE_EXTENSIONS = {
    "java": {".java"},
    "rust": {".rs"},
    "go": {".go"},
    "kotlin": {".kt"},
    "c": {".c", ".h"},
    "c++": {".cpp", ".cc", ".cxx", ".c++", ".h", ".hpp", ".hh", ".hxx"},
    "cpp": {".cpp", ".cc", ".cxx", ".c++", ".h", ".hpp", ".hh", ".hxx"},
}


def split_input_scope(input_files, primary, declared_targets, language):
    """Return (reduced_source_targets, source_dependency_files).

    reduction_targets only contains source files of the entry language that are
    actually subject to reduction.  All remaining input files (dependency
    jars, config/data files, support source siblings) are source dependencies
    required by the oracle and must stay in the input tree unchanged.
    """
    lang = (language or "c").lower()
    exts = SOURCE_EXTENSIONS.get(lang, set())
    declared = []
    for rel in (declared_targets or []):
        if rel in input_files and rel not in declared:
            declared.append(rel)
    if primary not in declared:
        declared.insert(0, primary)
    targets = [rel for rel in declared if Path(rel).suffix.lower() in exts]
    if primary not in targets:
        targets.insert(0, primary)
    dep_files = [rel for rel in input_files if rel not in set(targets)]
    return targets, dep_files


def normalize_existing_entries():
    """Migrate existing metadata.json to explicit input scope fields in place.

    Does not move/delete any input file and does not touch predict.sh; oracle
    behaviour is unchanged.  Only metadata.json is rewritten.
    """
    meta_paths = sorted((DATASET / "datasets").glob("*/*/metadata.json"))
    changed = 0
    for meta_path in meta_paths:
        entry_dir = meta_path.parent
        raw = meta_path.read_text()
        m = re.search(r'\n( +)"', raw)
        indent = len(m.group(1)) if m else 2
        meta = json.loads(raw)
        inp = meta.get("input", {})
        input_files = inp.get("files") or []
        primary = inp.get("primary")
        if not primary or primary not in input_files:
            print("SKIP missing primary", meta_path)
            continue
        declared = inp.get("reduction_targets") or [primary]
        targets, deps = split_input_scope(input_files, primary, declared, meta.get("language"))
        inp["reduction_targets"] = targets
        inp["source_dependency_files"] = deps
        note = inp.get("note", "")
        if note.startswith("all ") and "jointly reducible" in note:
            inp["note"] = (
                "the multi-file bug-triggering reproducer project from the bug report; "
                "input.reduction_targets lists the source files that are reduced, "
                "input.source_dependency_files lists dependency/support files required by the oracle"
            )
        meta_path.write_text(json.dumps(meta, indent=indent) + "\n")
        changed += 1
        print(f"{meta['entry_id']}: targets={len(targets)} deps={len(deps)}")
    print(f"normalized {changed} entries")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rewrite(txt: str) -> str:
    txt = txt.replace("$SCRIPT_DIR/javac8u20.jar", "/opt/aux/javac8u20.jar")
    txt = txt.replace("$SCRIPT_DIR/ecj.jar", "/opt/aux/ecj.jar")
    for a, b in MAP:
        txt = txt.replace(a, b)
    txt = txt.replace("env GOTOOLCHAIN=go1.24.0 /tmp/go/bin/go", "env GOTOOLCHAIN=local /opt/go/go1.24.0/bin/go")
    txt = txt.replace("env GOTOOLCHAIN=go1.26.0 /tmp/go/bin/go", "env GOTOOLCHAIN=local /opt/go/go1.26.0/bin/go")
    txt = txt.replace("env GOTOOLCHAIN=go1.27.1 /tmp/go/bin/go", "env GOTOOLCHAIN=local /opt/go/go1.27.1/bin/go")
    txt = txt.replace("GOTOOLCHAIN=go1.26.0 timeout 45 /tmp/go/bin/go", "GOTOOLCHAIN=local timeout 45 /opt/go/go1.26.0/bin/go")
    txt = txt.replace("GOTOOLCHAIN=go1.26.0 timeout 60 /tmp/go/bin/go", "GOTOOLCHAIN=local timeout 60 /opt/go/go1.26.0/bin/go")
    txt = txt.replace("/tmp/go/bin/go", "/opt/go/go1.22.5/bin/go")
    txt = txt.replace("/tmp/go1275/bin/go", "/opt/go/go1.27.5/bin/go")
    for v in ("1.24.0", "1.26.0", "1.27.1", "1.27.5", "1.27rc1"):
        txt = txt.replace(f"GOTOOLCHAIN=go{v} /opt/go/go1.22.5/bin/go", f"GOTOOLCHAIN=local /opt/go/go{v}/bin/go")
        txt = txt.replace(f"GOTOOLCHAIN=go{v} /opt/go/go1.27.5/bin/go", f"GOTOOLCHAIN=local /opt/go/go{v}/bin/go")
    return txt


def entry_id(comp, cand):
    base = cand.rsplit("/", 1)[-1]
    part = base.split("#", 1)[1] if "#" in base else base
    m = re.search(r"(\d+)", part)
    return f"{comp}-{m.group(1)}"


def render(entry_id_str, oracle, image, upstream_path, cand_name,
           memory="2g", pids_limit=128):
    tpl = TEMPLATE
    return (tpl.replace("{{ENTRY_ID}}", entry_id_str)
               .replace("{{ORACLE_UPSTREAM_PATH}}", upstream_path)
               .replace("{{ORACLE_SHA256}}", hashlib.sha256(oracle.encode()).hexdigest())
               .replace("{{CANDIDATE_NAME}}", cand_name)
               .replace("{{ORACLE_BODY}}", oracle.rstrip("\n"))
               .replace("{{IMAGE}}", image)
               .replace("{{PREDICT_MEMORY}}", str(memory))
               .replace("{{PIDS_LIMIT}}", str(pids_limit)))


def oracle_accepts_directory(oracle: str) -> bool:
    """Whether the oracle's $1 accepts a directory (a project candidate)."""
    return bool(re.search(r'\[\s+(?:!\s+)?-d\s+"\$(?:1|arg|input|src|cand|file|f|seed)"\s+\]', oracle))


def main():
    if "--normalize-existing" in sys.argv:
        normalize_existing_entries()
        return
    rows = list(csv.DictReader(MATRIX.open()))
    seen = set()
    made = []
    for r in rows:
        comp, cls, cand = r["compiler"], r["class"], r["candidate"]
        if ONLY_CANDIDATES and cand not in ONLY_CANDIDATES:
            continue
        if cand in seen:
            continue
        vfile = BENCH / "verify" / cand / "verification.json"
        if not vfile.exists():
            continue
        v = json.loads(vfile.read_text())
        if v.get("status") != "verified" or v.get("class") != cls:
            continue
        if cand in seen:
            continue
        seen.add(cand)
        if cand in EXISTING:
            continue
        if cand in MULTI_FILE and not v.get("seed_files"):
            print("SKIP multi-file without seed_files", cand); continue

        comp_dir = {"GCC": "gcc", "Clang": "clang", "Rust": "rust", "javac": "javac",
                    "ECJ": "ecj", "CheckerFramework": "checkerframework",
                    "Go": "go", "Kotlin": "kotlin"}.get(comp, comp.lower())
        eid = entry_id(comp_dir, cand)
        fam = comp_dir
        image = v.get("image") or (OLD_GCC_IMAGE if cand in OLD_GCC_CANDIDATES else FAMILY_IMAGE[fam])

        # oracle source
        oracle_src = None
        for p in (v.get("oracle") or "", f"verify/{cand}/r.sh", f"checkers/{cand}/r.sh"):
            if p and (BENCH / p).exists():
                oracle_src = BENCH / p
                break
        if oracle_src is None:
            print("NO ORACLE", cand); continue
        oracle = rewrite(oracle_src.read_text())
        # checkers/*.r.sh only read CFILE; let them take the candidate as $1
        oracle = re.sub(r"CFILE=\$\{CFILE:-(\$ROOT/seeds/[^}]+)\}", r"CFILE=${1:-${CFILE:-\1}}", oracle)

        # seed: either the legacy single seed_file or a multi-file seed_files
        # list (all paths relative to BENCH).  Multi-file relative paths are
        # kept relative to the candidate directory (verify/<candidate>/), so
        # oracles that reference $HERE/seed/... keep working.
        seed_rel = v.get("seed_file")
        seed_path = BENCH / seed_rel if seed_rel else None
        seed_files_rel = v.get("seed_files")
        if seed_path is None or (not seed_path.is_file() and not (seed_path.is_dir() and seed_files_rel)):
            print("NO SEED", cand); continue

        multi_file = bool(seed_files_rel)
        if multi_file:
            candidate_root = BENCH / "verify" / cand
            seed_paths = []
            for item in seed_files_rel:
                p = BENCH / item
                if not p.exists():
                    print("MISSING SEED FILE", cand, item); seed_paths = []; break
                if p.is_dir():
                    seed_paths.extend(sorted(q for q in p.rglob("*") if q.is_file()))
                else:
                    seed_paths.append(p)
            if not seed_paths:
                continue
            if seed_path not in seed_paths:
                seed_paths.append(seed_path)
                seed_paths.sort()
            try:
                seed_root = candidate_root
                if not all(str(p).startswith(str(seed_root) + os.sep) or p == seed_root
                           for p in seed_paths):
                    seed_root = Path(os.path.commonpath([str(p.parent) for p in seed_paths]))
            except ValueError:
                seed_root = Path(os.path.commonpath([str(p.parent) for p in seed_paths]))
            primary_rel = seed_path.relative_to(seed_root).as_posix()
        else:
            ext = seed_path.suffix
            primary_rel = "seed" + ext

        dest = DATASET / "datasets" / comp_dir / eid
        if dest.exists():
            shutil.rmtree(dest)
        (dest / "input").mkdir(parents=True)
        if multi_file:
            for p in seed_paths:
                target = dest / "input" / p.relative_to(seed_root)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, target)
        else:
            shutil.copy2(seed_path, dest / "input" / primary_rel)

        # If the oracle accepts a directory as its first argument, pass the
        # primary's directory (the project root inside the workdir); otherwise
        # pass the primary file itself.
        oracle_arg = primary_rel
        if oracle_accepts_directory(oracle):
            if multi_file:
                oracle_arg = primary_rel.split("/", 1)[0] if "/" in primary_rel else "."
            else:
                parent = Path(primary_rel).parent.as_posix()
                oracle_arg = parent if parent and parent != "." else "."

        input_files = sorted(p.relative_to(dest).as_posix()
                             for p in (dest / "input").rglob("*") if p.is_file())
        primary_meta = f"input/{primary_rel}"
        if primary_meta in input_files:
            input_files.remove(primary_meta)
            input_files.insert(0, primary_meta)
        input_sha = {rel: sha256_file(dest / rel) for rel in input_files}
        note = ("the bug-triggering reproducer from the bug report" if not multi_file
                else "the multi-file bug-triggering reproducer project from the bug report; "
                     "input.primary names the file a candidate replaces, the other input "
                     "files are its support siblings")

        resources = v.get("resources") or {}
        pred = render(eid, oracle, image, r["url"], oracle_arg,
                      memory=resources.get("memory", "2g"),
                      pids_limit=resources.get("pids_limit", 128))
        (dest / "predict.sh").write_text(pred)
        (dest / "predict.sh").chmod(0o755)

        image_id = subprocess.run(["docker", "image", "inspect", image, "--format", "{{.Id}}"],
                                  capture_output=True, text=True).stdout.strip()
        meta = {
            "entry_id": eid,
            "compiler": comp_dir,
            "bug_id": re.search(r"\d+", cand).group(0),
            "language": v.get("language") or LANG[fam],
            "source_language": v.get("source_language") or v.get("language") or LANG[fam],
            "defect_class": DEFECT[cls],
            "image": image,
            "image_id": image_id,
            "image_build": {
                "dockerfile": f"docker/Dockerfile.toolchain-{'gcc' if cand in OLD_GCC_CANDIDATES else 'c-cpp' if fam in ('gcc', 'clang') else 'jvm-compilers' if fam in ('javac', 'ecj', 'checkerframework', 'kotlin') else 'rustc-compilers' if fam == 'rust' else fam}",
                "base_image": "runtime:14.04" if cand in OLD_GCC_CANDIDATES else "ubuntu:24.04",
                "build_script": "docker/build-all.sh",
                "note": "shared toolchain image; entries with the same environment use it directly",
            },
            "source": {
                "repo": r["url"].rsplit("/", 1)[0] if "/issues/" in r["url"] or "/bugzilla" in r["url"] or "youtrack" in r["url"] else r["url"],
                "path": cand,
                "notes": f"bug report {r['url']}; reproducer extracted from the report, verified with {v.get('compiler_version')}",
            },
            "entry_point": "predict.sh",
            "input": {
                "directory": "input",
                "files": input_files,
                "primary": primary_meta,
                "sha256": input_sha,
                "note": note,
            },
            "scripts": {
                "predict.sh": "the single entry point: judges a candidate and exits 0 (still reproduces) or 1 (rejected)",
            },
            "oracle": {
                "canonical": "predict.sh",
                "canonical_sha256": sha256_file(dest / "predict.sh"),
                "scheduling": "strict",
                "source": f"bug-specific strict oracle for {cand} (producer-side)",
                "upstream_path": cand,
                "upstream_note": v.get("notes", ""),
                "exit_codes": {
                    "0": "interesting: candidate still reproduces this defect",
                    "1": "rejected: candidate does not reproduce this defect (or reproduces a different one)",
                    "125": "infrastructure failure: harness or container problem",
                },
                "defect_class": cls,
                "observed": v.get("observed", ""),
                "hang_stack": v.get("hang_stack", ""),
                "variants": [],
            },
            "files": {
                "predict.sh": sha256_file(dest / "predict.sh"),
                **input_sha,
            },
        }
        rt = v.get("reduction_targets")
        declared_rels = []
        if rt:
            tlist = []
            for item in rt:
                p = BENCH / item
                try:
                    rel = p.relative_to(seed_root).as_posix()
                except Exception:
                    print("BAD REDUCTION TARGET", cand, item); continue
                if ("input/" + rel) in input_sha:
                    tlist.append("input/" + rel)
            declared_rels = tlist
        source_targets, dep_files = split_input_scope(
            input_files, primary_meta, declared_rels or [primary_meta], meta["language"])
        meta["input"]["reduction_targets"] = source_targets
        meta["input"]["source_dependency_files"] = dep_files
        (dest / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
        made.append((comp_dir, eid, cand))
        print("OK", comp_dir, eid, cand, flush=True)
    print("generated", len(made))


if __name__ == "__main__":
    main()
