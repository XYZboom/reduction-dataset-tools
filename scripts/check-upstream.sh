#!/bin/bash
# Check that every upstream Rust and XML oracle reproduces its own defect in
# the self-owned toolchain images.
#
#   ./check-upstream.sh rust   -- the Rust entries
#   ./check-upstream.sh xml    -- the XML entries
#
# The Rust entries that call the bare `rustc` need the nightly their bug
# report names as the default toolchain; the ones that call `rustup run`
# do not.
set -uo pipefail

# The upstream benchmark directory.  It is named by the environment, like in
# the other tools of this repository.
readonly UPSTREAM="${UPSTREAM_BENCHMARK:?set UPSTREAM_BENCHMARK to the upstream benchmark directory}"
readonly RUST_IMAGE=program-reduction/toolchain-rust:latest
readonly XML_IMAGE=program-reduction/toolchain-xml:latest

# entry id -> the nightly that is the default toolchain of that entry.
declare -A RUST_DEFAULT=(
  [rust-70746]=nightly-2020-10-21
  [rust-77993]=nightly-2020-10-21
  [rust-78336]=nightly-2020-10-20
  [rust-78622]=nightly-2020-10-24
)

check_rust() {
  local entry="$1"
  local dir="$UPSTREAM/$entry"
  local work
  work=$(mktemp -d)
  cp "$dir/mutant.rs" "$dir/r.sh" "$work/"
  local path="/opt/rust/${RUST_DEFAULT[$entry]:-nightly-2020-11-05}/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
  local out
  out=$(timeout 600 docker run --rm --network none --cpus 2 --memory 4g \
    --entrypoint /bin/bash -e "PATH=$path" \
    -v "$work:/results:rw" -w /results "$RUST_IMAGE" \
    -c 'bash r.sh; echo "EXITCODE=$?"' 2>&1 | tail -1)
  rm -rf "$work"
  printf '%-14s %s\n' "$entry" "$out"
}

check_xml() {
  local entry="$1"
  local dir="$UPSTREAM/xml/$entry"
  local work
  work=$(mktemp -d)
  cp "$dir/input.xml" "$dir/r.sh" "$work/"
  local out
  out=$(timeout 600 docker run --rm --network none --cpus 2 --memory 4g \
    --entrypoint /bin/bash \
    -v "$work:/results:rw" -w /results "$XML_IMAGE" \
    -c 'bash r.sh; echo "EXITCODE=$?"' 2>&1 | tail -1)
  rm -rf "$work"
  printf '%-18s %s\n' "$entry" "$out"
}

case "${1:-}" in
  rust)
    for entry in "$UPSTREAM"/rust-*; do
      check_rust "$(basename "$entry")"
    done
    ;;
  xml)
    for entry in "$UPSTREAM"/xml/xml-*; do
      check_xml "$(basename "$entry")"
    done
    ;;
  *)
    echo "usage: $0 {rust|xml}" >&2
    exit 2
    ;;
esac
