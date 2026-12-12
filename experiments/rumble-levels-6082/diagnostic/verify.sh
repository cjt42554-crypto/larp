#!/usr/bin/env bash
set -euo pipefail
repo=$(git -C "${1:-.}" rev-parse --show-toplevel)
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
base=e59310e272f0701ca7c26a5eef8dfa144844bf9e
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export CARGO_TARGET_DIR="$tmp/target"
mkdir -p "$tmp/patched" "$tmp/fixture/src"
cp "$here"/fixture/{Cargo.toml,Cargo.lock,generate.py,template.rs} "$tmp/fixture/"
cd "$tmp/patched"
modules=crates/larp-hle/src/modules
git -C "$repo" archive "$base" -- "$modules"/gameinput.rs "$modules"/gameinput/{playstation,sdl}.rs | tar -xf -
git apply --check --whitespace=error "$here/rumble-probe.patch"
git apply --whitespace=error "$here/rumble-probe.patch"
sha256sum -c "$here/expected.sha256"
cd "$tmp/fixture"
python3 generate.py
cargo test --locked --features diagnostics
cargo run --quiet --locked --features diagnostics -- on 2> "$tmp/trace.txt"
python3 "$here/extract.py" "$tmp/trace.txt" > "$tmp/sample.tsv"
diff -u "$here/synthetic.tsv" "$tmp/sample.tsv"
cargo run --quiet --locked --features diagnostics -- off
cargo run --quiet --locked --no-default-features -- on
python3 -B "$here/test_extract.py"
