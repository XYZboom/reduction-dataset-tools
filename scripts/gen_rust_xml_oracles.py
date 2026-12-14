#!/usr/bin/env python3
"""Generate the parallel-scheduled oracles of the Rust and XML families.

The upstream Perses oracle of every bug is the source of truth: its
configuration is copied verbatim and its checks are kept as they are.  Only
the scheduling changes -- the stages that do not depend on each other run
concurrently, each in its own temporary directory.

The Rust entries come in six shapes and the XML entries all share one, so the
templates below are per shape and the per-bug values (the toolchain versions,
the BaseX versions, the query) are taken from the upstream script.

Usage:
    UPSTREAM_BENCHMARK=<benchmark dir> python3 scripts/gen_rust_xml_oracles.py
"""
from __future__ import annotations

import os
import re
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = Path(os.environ["UPSTREAM_BENCHMARK"])
ORACLE_DIR = TOOLS_ROOT / "oracles"

# The scheduler every parallel oracle shares.  It is the one of the clang and
# gcc oracles: every concurrent stage gets its own directory, because the
# upstream stages share the names of the files they produce.
SCHEDULER = '''# ------------------------------------------------------------------------------
# Scheduler
# ------------------------------------------------------------------------------
# Every concurrent stage runs in its own directory, because the upstream stages
# share the names of the files they produce.
WORK_DIR=$(pwd)
FILE_ABS="$WORK_DIR/$FILE"

CLEANUP_DIRS=()
cleanup() {
    for dir in "${CLEANUP_DIRS[@]}"; do
        rm -rf "$dir"
    done
}
trap cleanup EXIT

# launch <label> <function> [args...] -- run the function in its own temporary
# directory, concurrently with the other launched jobs
launch() {
    local label=$1
    shift
    local tmp_dir
    tmp_dir=$(mktemp -d "/tmp/parallel_r_${label}.XXXXXX")
    CLEANUP_DIRS+=("$tmp_dir")
    LAST_DIR="$tmp_dir"
    (
        cp "$FILE_ABS" "$tmp_dir/" || exit 1
        cd "$tmp_dir" || exit 1
        "$@"
    ) &
    LAST_PID=$!
}

# wait_all <pid>... -- wait for all jobs; if any of them failed, kill the rest
# and exit 1 (the same verdict as the serial upstream script)
wait_all() {
    local pids=("$@")
    local count=${#pids[@]}
    local status=0
    while [ $count -gt 0 ]; do
        wait -n
        status=$?
        if [ $status -ne 0 ]; then
            kill "${pids[@]}" 2>/dev/null
            exit 1
        fi
        count=$((count - 1))
    done
}
'''


def header(entry: str, upstream_path: str, what: str) -> str:
    return f'''#!/bin/bash

# Parallel-scheduled oracle for {entry}.
#
# The checks are the upstream Perses oracle of this bug
# ({upstream_path}); only the scheduling changes: {what}
# Each stage runs in its own temporary directory, because the upstream stages
# share the names of the files they produce.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect
'''


def write_oracle(entry: str, text: str) -> None:
    ORACLE_DIR.mkdir(parents=True, exist_ok=True)
    (ORACLE_DIR / f"{entry}.oracle.sh").write_text(text, encoding="utf-8")
    print(f"[ok] {entry}.oracle.sh")


# ---------------------------------------------------------------------------
# Rust
# ---------------------------------------------------------------------------

# The Rust entries, with the default toolchain of their image: the nightly
# their bug report names.  The entries that call `rustup run` do not use it,
# but the ones that call the bare `rustc` need it to be that exact nightly.
RUST_DEFAULT = {
    "rust-44800": "nightly-2020-11-05",
    "rust-63791": "nightly-2020-11-05",
    "rust-65934": "nightly-2020-11-05",
    "rust-69039": "nightly-2020-11-05",
    "rust-70746": "nightly-2020-10-21",
    "rust-77002": "nightly-2020-11-05",
    "rust-77993": "nightly-2020-10-21",
    "rust-78336": "nightly-2020-10-20",
    "rust-78622": "nightly-2020-10-24",
}


def rust_body(entry: str) -> str:
    upstream = (UPSTREAM / entry / "r.sh").read_text(encoding="utf-8")

    # The configuration of the upstream script: everything up to the first
    # check.  It is copied verbatim.
    lines = upstream.splitlines()
    config_end = next(
        i for i, line in enumerate(lines)
        if line.strip().startswith(("if !", "if [", "if timeout", "readonly OUTPUT"))
        and "FILE" not in line and "EXE" not in line and "TIMEOUT=" not in line
    )
    config = "\n".join(lines[:config_end]).rstrip()

    body = header(entry, f"benchmark/{entry}/r.sh",
                  "the independent stages run concurrently.")

    # The scheduler copies the candidate into the directory of each stage, so
    # it needs the name of the candidate.  The upstream scripts that name it
    # literally (mutant.rs) get the variable here.
    if 'readonly FILE=' not in config:
        config = 'readonly FILE="mutant.rs"\n\n' + config

    if entry == "rust-44800":
        body += f'''
# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
{config}

readonly EXE_WRONG="./wrong.out"
readonly EXE_CORRECT="./correct.out"
readonly EXE_CORRECT_2="./correct_2.out"

readonly OUTPUT_WRONG="wrong_output.txt"
readonly OUTPUT_CORRECT_1="correct_output.txt"
readonly OUTPUT_CORRECT_2="correct_output_2.txt"

{SCHEDULER}
# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# The buggy compiler must build the program, and the program must misbehave
# under valgrind.
check_wrong() {{
    if ! timeout -s 9 60 rustup run "${{BUGGY_RUSTC_VERSION}}" rustc -o "${{EXE_WRONG}}" "${{FILE}}"; then
        return 1
    fi
    if (timeout -s 9 30 valgrind "${{EXE_WRONG}}") &> "${{OUTPUT_WRONG}}"; then
        return 1
    fi
    return 0
}}

# The correct compiler must build the program, and the program must be clean
# under valgrind.
check_correct() {{
    if ! timeout -s 9 60 rustup run "${{CORRECT_RUSTC_VERSION}}" rustc -o "${{EXE_CORRECT}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 valgrind "${{EXE_CORRECT}}"; then
        return 1
    fi
    timeout -s 9 30 "${{EXE_CORRECT}}" &> "${{OUTPUT_CORRECT_1}}"
    return 0
}}

# The second correct compiler must build the program, and the program must be
# clean under valgrind.
check_correct_2() {{
    if ! timeout -s 9 60 rustup run "${{CORRECT_RUSTC_VERSION_2}}" rustc -o "${{EXE_CORRECT_2}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 valgrind "${{EXE_CORRECT_2}}"; then
        return 1
    fi
    timeout -s 9 30 "${{EXE_CORRECT_2}}" &> "${{OUTPUT_CORRECT_2}}"
    return 0
}}

# ------------------------------------------------------------------------------
# Phase 1: the three builds, which do not depend on each other
# ------------------------------------------------------------------------------
launch wrong check_wrong; pid_wrong=$LAST_PID; dir_wrong=$LAST_DIR
launch correct check_correct; pid_correct=$LAST_PID; dir_correct=$LAST_DIR
launch correct_2 check_correct_2; pid_correct_2=$LAST_PID; dir_correct_2=$LAST_DIR

wait_all "$pid_wrong" "$pid_correct" "$pid_correct_2"

# ------------------------------------------------------------------------------
# Phase 2: the two correct builds must produce the same output
# ------------------------------------------------------------------------------
if ! diff -q "${{dir_correct}}/${{OUTPUT_CORRECT_1}}" "${{dir_correct_2}}/${{OUTPUT_CORRECT_2}}" > /dev/null; then
    exit 1
fi

exit 0
'''
        return body

    if entry == "rust-63791":
        body += f'''
# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
{config}

readonly EXE_WRONG="./wrong.out"
readonly EXE_CORRECT="./correct.out"
readonly EXE_CORRECT_2="./correct_2.out"

readonly OUTPUT_WRONG="wrong_output.txt"
readonly OUTPUT_CORRECT_1="correct_output.txt"
readonly OUTPUT_CORRECT_2="correct_output_2.txt"

{SCHEDULER}
# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# The buggy compiler must build the program, and the program must crash.
check_wrong() {{
    if ! timeout -s 9 60 rustup run "${{RUSTC_VERSION}}" rustc -C target-cpu=haswell ${{EXTRA_FLAGS}} -o "${{EXE_WRONG}}" "${{FILE}}"; then
        return 1
    fi
    if (timeout -s 9 30 "${{EXE_WRONG}}") &> "${{OUTPUT_WRONG}}"; then
        return 1
    fi
    return 0
}}

# The same compiler with another target must build the program, and the
# program must run.
check_correct() {{
    if ! timeout -s 9 60 rustup run "${{RUSTC_VERSION}}" rustc -C target-cpu=ivybridge ${{EXTRA_FLAGS}} -o "${{EXE_CORRECT}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 "${{EXE_CORRECT}}" &> "${{OUTPUT_CORRECT_1}}"; then
        return 1
    fi
    return 0
}}

# The other compiler must build the program, and the program must run.
check_correct_2() {{
    if ! timeout -s 9 60 rustup run "${{CORRECT_RUSTC_VERSION}}" rustc -C target-cpu=haswell ${{EXTRA_FLAGS}} -o "${{EXE_CORRECT_2}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 "${{EXE_CORRECT_2}}" &> "${{OUTPUT_CORRECT_2}}"; then
        return 1
    fi
    return 0
}}

# ------------------------------------------------------------------------------
# Phase 1: the three builds, which do not depend on each other
# ------------------------------------------------------------------------------
launch wrong check_wrong; pid_wrong=$LAST_PID; dir_wrong=$LAST_DIR
launch correct check_correct; pid_correct=$LAST_PID; dir_correct=$LAST_DIR
launch correct_2 check_correct_2; pid_correct_2=$LAST_PID; dir_correct_2=$LAST_DIR

wait_all "$pid_wrong" "$pid_correct" "$pid_correct_2"

# ------------------------------------------------------------------------------
# Phase 2: the two correct builds must produce the same output, and the
# buggy build must produce a different one
# ------------------------------------------------------------------------------
if ! diff -q "${{dir_correct}}/${{OUTPUT_CORRECT_1}}" "${{dir_correct_2}}/${{OUTPUT_CORRECT_2}}" > /dev/null; then
    exit 1
fi

if diff -q "${{dir_wrong}}/${{OUTPUT_WRONG}}" "${{dir_correct}}/${{OUTPUT_CORRECT_1}}" > /dev/null; then
    exit 1
fi

exit 0
'''
        return body

    if entry in ("rust-65934", "rust-70746", "rust-77993", "rust-78336", "rust-78622"):
        # These entries check one compilation: the program must parse, and the
        # compilation must fail with the internal compiler error of the bug.
        if entry == "rust-65934":
            parse = 'timeout -s 9 30 rustup run "${VERSION}" rustc -Z parse-only mutant.rs'
            compile = ('timeout -s 9 30 rustup run "${VERSION}" rustc --crate-type=staticlib '
                       '-C debuginfo=2 -C opt-level=z -C target-cpu=skylake mutant.rs')
            greps = ['"error: internal compiler error:"', '"broken MIR in DefId"']
        elif entry == "rust-70746":
            parse = 'timeout -s 9 30 rustc -Z parse-only mutant.rs'
            compile = 'timeout -s 9 30 rustup run "${RUSTC_VERSION}" rustc mutant.rs'
            greps = ['"error: internal compiler error: src/librustc/traits/codegen/mod.rs"',
                     '"[FulfillmentError(Obligation(predicate=Binder(TraitPredicate(<dyn Callback<T1, Output = ()> as std::ops::FnMut<(usize,)>>))"']
        else:
            parse = 'timeout -s 9 30 rustc -Z parse-only mutant.rs'
            compile = ('timeout -s 9 30 rustc --crate-type=staticlib '
                       '-C debuginfo=2 -C opt-level=z -C target-cpu=skylake mutant.rs')
            greps = {
                "rust-77993": ['"error: internal compiler error: compiler/rustc_middle/src/ty/sty.rs:2150:18: tuple_fields called on non-tuple"',
                               '"thread \'rustc\' panicked at \'Box<Any>\', compiler/rustc_errors/src/lib.rs:945:9"',
                               '"note: the compiler unexpectedly panicked. this is a bug."'],
                "rust-78336": ['"thread \'rustc\' panicked at \'assertion failed: body.yield_ty.is_some() && universal_regions.yield_ty.is_some() ||"',
                               '"error: internal compiler error: unexpected panic"',
                               '"note: the compiler unexpectedly panicked. this is a bug."'],
                "rust-78622": ['"error: internal compiler error: compiler/rustc_typeck/src/collect/type_of.rs"',
                               '"thread \'rustc\' panicked at \'Box<Any>\'"',
                               '"note: the compiler unexpectedly panicked. this is a bug."'],
            }[entry]

        grep_block = "\n".join(
            f'''if ! grep --quiet --fixed-strings {g} "${{OUTPUT}}"; then
    return 1
fi''' for g in greps)

        body += f'''
# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
{config}

readonly OUTPUT="temp_compilation_output.tmp.txt"

{SCHEDULER}
# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# The program must be syntactically correct.
check_parse() {{
    if ! {parse}; then
        return 1
    fi
    return 0
}}

# The compilation must fail with the internal compiler error of the bug.
check_compile() {{
    if {compile} &> "${{OUTPUT}}"; then
        return 1
    fi
{grep_block}
    return 0
}}

# ------------------------------------------------------------------------------
# The two checks do not depend on each other
# ------------------------------------------------------------------------------
launch parse check_parse; pid_parse=$LAST_PID
launch compile check_compile; pid_compile=$LAST_PID

wait_all "$pid_parse" "$pid_compile"

exit 0
'''
        return body

    if entry == "rust-69039":
        body += f'''
# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
{config}

readonly EXE_WRONG="./wrong.out"
readonly EXE_CORRECT="./correct.out"
readonly EXE_CORRECT_2="./correct_2.out"

readonly OUTPUT_WRONG="wrong_output.txt"
readonly OUTPUT_CORRECT_1="correct_output.txt"
readonly OUTPUT_CORRECT_2="correct_output_2.txt"

{SCHEDULER}
# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# The buggy compiler must build the program, and the program must crash.
check_wrong() {{
    if ! timeout -s 9 60 rustup run "${{BUGGY_RUSTC_VERSION}}" rustc -o "${{EXE_WRONG}}" "${{FILE}}"; then
        return 1
    fi
    if (echo -e "a\\nb" | timeout -s 9 30 "${{EXE_WRONG}}") &> "${{OUTPUT_WRONG}}"; then
        return 1
    fi
    if ! grep "Segmentation fault" "${{OUTPUT_WRONG}}"; then
        return 1
    fi
    return 0
}}

# The fixed compiler must build the program, and the program must run.
check_correct() {{
    if ! timeout -s 9 60 rustup run "${{CORRECT_RUSTC_VERSION}}" rustc -o "${{EXE_CORRECT}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 echo -e "a\\nb" | "${{EXE_CORRECT}}" &> "${{OUTPUT_CORRECT_1}}"; then
        return 1
    fi
    return 0
}}

# The fixed compiler with another optimisation level must build the program,
# and the program must run.
check_correct_2() {{
    if ! timeout -s 9 60 rustup run "${{CORRECT_RUSTC_VERSION}}" rustc -Z mir-opt-level=2 -o "${{EXE_CORRECT_2}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 echo -e "a\\nb" | "${{EXE_CORRECT_2}}" &> "${{OUTPUT_CORRECT_2}}"; then
        return 1
    fi
    return 0
}}

# ------------------------------------------------------------------------------
# Phase 1: the three builds, which do not depend on each other
# ------------------------------------------------------------------------------
launch wrong check_wrong; pid_wrong=$LAST_PID; dir_wrong=$LAST_DIR
launch correct check_correct; pid_correct=$LAST_PID; dir_correct=$LAST_DIR
launch correct_2 check_correct_2; pid_correct_2=$LAST_PID; dir_correct_2=$LAST_DIR

wait_all "$pid_wrong" "$pid_correct" "$pid_correct_2"

# ------------------------------------------------------------------------------
# Phase 2: the two correct builds must produce the same output
# ------------------------------------------------------------------------------
if ! diff "${{dir_correct}}/${{OUTPUT_CORRECT_1}}" "${{dir_correct_2}}/${{OUTPUT_CORRECT_2}}"; then
    exit 1
fi

exit 0
'''
        return body

    if entry == "rust-77002":
        body += f'''
# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
{config}

readonly EXE_WRONG="./wrong.out"
readonly EXE_CORRECT="./correct.out"
readonly EXE_CORRECT_2="./correct_2.out"

readonly OUTPUT_WRONG="wrong_output.txt"
readonly OUTPUT_CORRECT_1="correct_output.txt"
readonly OUTPUT_CORRECT_2="correct_output_2.txt"

{SCHEDULER}
# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# The compiler with the faulty optimisation level must build the program, and
# the program must run and print something.
check_wrong() {{
    if ! timeout -s 9 60 rustup run "${{RUSTC_VERSION}}" rustc -Z mir-opt-level=2 -o "${{EXE_WRONG}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 "${{EXE_WRONG}}" &> "${{OUTPUT_WRONG}}"; then
        return 1
    fi
    if [[ ! -s "${{OUTPUT_WRONG}}" ]]; then
        return 1
    fi
    return 0
}}

# The compiler with the middle optimisation level must build the program, and
# the program must run.
check_correct() {{
    if ! timeout -s 9 60 rustup run "${{RUSTC_VERSION}}" rustc -Z mir-opt-level=1 -o "${{EXE_CORRECT}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 "${{EXE_CORRECT}}" &> "${{OUTPUT_CORRECT_1}}"; then
        return 1
    fi
    return 0
}}

# The compiler without the optimisation must build the program, and the program
# must run.
check_correct_2() {{
    if ! timeout -s 9 60 rustup run "${{RUSTC_VERSION}}" rustc -Z mir-opt-level=0 -o "${{EXE_CORRECT_2}}" "${{FILE}}"; then
        return 1
    fi
    if ! timeout -s 9 30 "${{EXE_CORRECT_2}}" &> "${{OUTPUT_CORRECT_2}}"; then
        return 1
    fi
    return 0
}}

# ------------------------------------------------------------------------------
# Phase 1: the three builds, which do not depend on each other
# ------------------------------------------------------------------------------
launch wrong check_wrong; pid_wrong=$LAST_PID; dir_wrong=$LAST_DIR
launch correct check_correct; pid_correct=$LAST_PID; dir_correct=$LAST_DIR
launch correct_2 check_correct_2; pid_correct_2=$LAST_PID; dir_correct_2=$LAST_DIR

wait_all "$pid_wrong" "$pid_correct" "$pid_correct_2"

# ------------------------------------------------------------------------------
# Phase 2: the two correct builds must produce the same output, and the
# faulty build must produce a different one
# ------------------------------------------------------------------------------
if ! diff -q "${{dir_correct}}/${{OUTPUT_CORRECT_1}}" "${{dir_correct_2}}/${{OUTPUT_CORRECT_2}}" > /dev/null; then
    exit 1
fi

if diff -q "${{dir_wrong}}/${{OUTPUT_WRONG}}" "${{dir_correct}}/${{OUTPUT_CORRECT_1}}" > /dev/null; then
    exit 1
fi

exit 0
'''
        return body

    raise SystemExit(f"no template for {entry}")


# ---------------------------------------------------------------------------
# XML
# ---------------------------------------------------------------------------

def xml_body(entry: str) -> str:
    upstream = (UPSTREAM / "xml" / entry / "r.sh").read_text(encoding="utf-8")
    good = re.search(r'GOOD_VERSION="([^"]+)"', upstream)
    bad = re.search(r'BAD_VERSION="([^"]+)"', upstream)
    query = re.search(r"QUERY='([^']*)'", upstream)
    if good is None or bad is None or query is None:
        raise SystemExit(f"cannot read the configuration of {entry}")
    good, bad, query = good.group(1), bad.group(1), query.group(1)

    return f'''#!/bin/bash

# Parallel-scheduled oracle for {entry}.
#
# The checks are the upstream Perses oracle of this bug
# (benchmark/xml/{entry}/r.sh); only the scheduling changes: the three runs
# (the reference implementation, the BaseX version of the bug and the fixed
# BaseX version) do not depend on each other and run concurrently.  Each run
# happens in its own temporary directory, because the upstream runs share the
# names <name>_raw_result.xml and <name>_processed_result.txt.
#
# exit 0 -- the candidate still reproduces the defect
# exit 1 -- the candidate does not reproduce the defect

# --- configuration: copied VERBATIM from the upstream r.sh of this bug ---
ulimit -t 60

TIMEOUT=30

GOOD_VERSION="{good}"
BAD_VERSION="{bad}"

if [ -z "${{XML_JAR_DIR}}" ]; then
  echo "Error: XML_JAR_DIR is not set."
  exit 1
fi

readonly FILE="input.xml"
QUERY='{query}'

{SCHEDULER}
# ------------------------------------------------------------------------------
# Checks (identical to the upstream r.sh, only the scheduling differs)
# ------------------------------------------------------------------------------

# The reference implementation: Saxon.
check_reference() {{
    echo $QUERY > query.xq
    timeout -s 9 $TIMEOUT java -cp "${{XML_JAR_DIR}}/saxon-he-12.4.jar:${{XML_JAR_DIR}}/xmlresolver-5.2.0.jar" \\
      net.sf.saxon.Query -s:./input.xml -q:./query.xq > saxon_raw_result.xml 2>&1
}}

# The BaseX version of the bug.
check_basex_bad() {{
    echo $QUERY > query.xq
    timeout -s 9 $TIMEOUT java -cp "${{XML_JAR_DIR}}/basex-${{BAD_VERSION}}.jar" \\
      org.basex.BaseX -i input.xml query.xq > basex_bad_raw_result.xml 2>&1
}}

# The fixed BaseX version.
check_basex_good() {{
    echo $QUERY > query.xq
    timeout -s 9 $TIMEOUT java -cp "${{XML_JAR_DIR}}/basex-${{GOOD_VERSION}}.jar" \\
      org.basex.BaseX -i input.xml query.xq > basex_good_raw_result.xml 2>&1
}}

# ------------------------------------------------------------------------------
# The three runs do not depend on each other
# ------------------------------------------------------------------------------
launch reference check_reference; pid_reference=$LAST_PID; dir_reference=$LAST_DIR
launch basex_bad check_basex_bad; pid_basex_bad=$LAST_PID; dir_basex_bad=$LAST_DIR
launch basex_good check_basex_good; pid_basex_good=$LAST_PID; dir_basex_good=$LAST_DIR

wait_all "$pid_reference" "$pid_basex_bad" "$pid_basex_good"

# ------------------------------------------------------------------------------
# Process the three answers
# ------------------------------------------------------------------------------
grep -o 'id="[^"]*"' "${{dir_reference}}/saxon_raw_result.xml" \\
  | grep -v '^[[:space:]]*$' > "${{dir_reference}}/saxon_processed_result.txt"

grep -o 'id="[^"]*"' "${{dir_basex_bad}}/basex_bad_raw_result.xml" \\
  | grep -v '^[[:space:]]*$' > "${{dir_basex_bad}}/basex_bad_processed_result.txt"

grep -o 'id="[^"]*"' "${{dir_basex_good}}/basex_good_raw_result.xml" \\
  | grep -v '^[[:space:]]*$' > "${{dir_basex_good}}/basex_good_processed_result.txt"

# the output of bad basex version should be different from the output of reference
if diff "${{dir_reference}}/saxon_processed_result.txt" \\
    "${{dir_basex_bad}}/basex_bad_processed_result.txt" > /dev/null 2>&1; then
  exit 1
fi

# the output of good basex version should be the same as the output of reference
if ! diff "${{dir_reference}}/saxon_processed_result.txt" \\
    "${{dir_basex_good}}/basex_good_processed_result.txt" > /dev/null 2>&1; then
  exit 1
fi

exit 0
'''


def main() -> int:
    for entry in sorted(p.name for p in UPSTREAM.glob("rust-*")):
        write_oracle(entry, rust_body(entry))
    for entry in sorted(p.name for p in (UPSTREAM / "xml").glob("xml-*")):
        write_oracle(entry, xml_body(entry))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
