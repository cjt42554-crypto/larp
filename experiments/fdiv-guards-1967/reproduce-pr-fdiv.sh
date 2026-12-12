#!/usr/bin/env bash
set -euo pipefail

if (( $# != 3 )); then
    printf 'Usage: %s LARP_GIT_REPOSITORY DXC_EXECUTABLE OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi

bundle=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$1" && pwd)
dxc=$(realpath -- "$2")
mkdir -p -- "$3"
output=$(cd -- "$3" && pwd)
run=$(mktemp -d "$output/witness.XXXXXXXX")
mkdir -- "$run/checkout" "$run/dxil"

head=11391f3a8f03424e47f8746638732ddbe7ab50c2
git -C "$repo" archive "$head" | tar -x -C "$run/checkout"
git -C "$run/checkout" apply --check --whitespace=error "$bundle/pr-fdiv-witness.patch"
git -C "$run/checkout" apply --whitespace=error "$bundle/pr-fdiv-witness.patch"

printf 'Evidence directory %s\n' "$run"
export FOLD_1967_WITNESS_DIR="$run/dxil"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$run/target}"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
cd -- "$run/checkout"
cargo test --locked -j 2 -p larp-shader --lib -- --ignored --exact \
    emit::bitcode::opt::legacy_mul_fold_tests::fdiv_encoding_witness --nocapture > "$run/test.log" 2>&1
grep -E '^cpu |^[us]div-|^test result: ok\. 1 passed;' "$run/test.log"
grep -q '^test result: ok\. 1 passed;' "$run/test.log"

cases=(normal overflow plus-zero minus-zero negative boundary)
for variant in "${cases[@]}"; do
    name="udiv-$variant"
    if "$dxc" -dumpbin "$run/dxil/$name.dxil" > "$run/dxil/$name.log" 2>&1; then
        printf '%s unexpectedly passed DXIL decoding\n' "$name" >&2
        exit 1
    fi
    grep -q 'Invalid record' "$run/dxil/$name.log"
    printf '%s: Invalid record\n' "$name"
done

for variant in "${cases[@]}"; do
    name="sdiv-$variant"
    "$dxc" -dumpbin "$run/dxil/$name.dxil" > "$run/dxil/$name.log" 2>&1
    grep -q 'fdiv float' "$run/dxil/$name.log"
    grep -q 'select i1' "$run/dxil/$name.log"
    printf '%s: decoded fdiv float and select i1\n' "$name"
done
