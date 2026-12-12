#!/usr/bin/env bash
set -euo pipefail

bundle=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "${LARP_REPO:?path to the larp Git repository}" && pwd)
mode="${1:?choose update or source-zero}"
new=171c18a73e37a02b61beda09af0293691e294de1
case "$mode" in
    update) base=11391f3a8f03424e47f8746638732ddbe7ab50c2; fixture=fdiv_fixture.rs ;;
    source-zero) base="$new"; fixture=integer_fixture.rs ;;
    *) exit 2 ;;
esac
cargo_cmd=${CARGO:-cargo}
dxc=${DXC:-dxc}
dxv=${DXV:-dxv}
jobs=${FDIV_BUILD_JOBS:-1}
target=${FDIV_WINDOWS_TARGET:-x86_64-pc-windows-gnu}
mkdir -p -- "${FDIV_BUILD_OUTPUT:-$bundle/out}/$mode"
output=$(cd -- "${FDIV_BUILD_OUTPUT:-$bundle/out}/$mode" && pwd)
mkdir -p -- "${FDIV_NATIVE_TARGET_DIR:-$output/target-native}" "${FDIV_WINDOWS_TARGET_DIR:-$output/target-windows}"
native_target=$(cd -- "${FDIV_NATIVE_TARGET_DIR:-$output/target-native}" && pwd)
windows_target=$(cd -- "${FDIV_WINDOWS_TARGET_DIR:-$output/target-windows}" && pwd)
reference=''
if [[ -n ${FDIV_COMPARE_DIR:-} ]]; then
    reference=$(cd -- "$FDIV_COMPARE_DIR" && pwd)
fi
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0

work=$(mktemp -d "$output/build.XXXXXXXX")
printf 'FDiv build %s\n' "$work"
for variant in base candidate; do
    src="$work/$variant"
    mkdir -p "$src" "$work/raw/$variant" "$work/validated/$variant"
    ref="$base"
    if [[ $variant == candidate ]]; then ref="$new"; fi
    git -C "$repo" archive "$ref" | tar -x -C "$src"
    python3 "$bundle/prepare.py" "$src" "$fixture"
    if ! (
        cd "$src"
        export CARGO_TARGET_DIR="$native_target"
        export LARP_FDIV_FIXTURE_OUTPUT="$work/raw/$variant"
        export LARP_FDIV_FIXTURE_VARIANT="$variant"
        "$cargo_cmd" test --locked -j "$jobs" -p larp-shader --lib -- --ignored --exact \
            emit::bitcode::opt::fdiv_fixture::write_fdiv_fixtures --nocapture
    ) > "$work/$variant.log" 2>&1; then
        tail -45 "$work/$variant.log"
        exit 1
    fi
    grep -q '^test result: ok\. 1 passed;' "$work/$variant.log"
    for file in "$work/raw/$variant/"*.dxil; do
        name=$(basename "$file" .dxil)
        signed="$work/validated/$variant/$name.dxil"
        dump="$work/validated/$variant/$name.disasm"
        "$dxv" -o="$signed" "$file" > "$work/validated/$variant/$name.dxv.log" 2>&1
        grep -q 'Validation succeeded' "$work/validated/$variant/$name.dxv.log"
        "$dxc" -dumpbin "$signed" > "$dump"
        grep -q 'fdiv float' "$dump"
        grep -q 'NumThreads=(1,1,1)' "$dump"
        grep -q 't0,space1' "$dump"
        grep -q 'u1,space1' "$dump"
        selects=$(awk '/select i1/ { ++n } END { print n+0 }' "$dump")
        grep -Fq "fixture=$name selects=$selects expected=$selects" "$work/$variant.log"
        printf '%s\t%s\tfdiv\tselects=%s\tDXV_PASS\n' "$variant" "$name" "$selects"
        if [[ -n $reference ]]; then
            cmp -- "$signed" "$reference/$variant/$name.dxil"
            printf '%s\t%s\tPASS1_BYTE_IDENTICAL\n' "$variant" "$name"
        fi
    done
done | tee "$work/validation.tsv"

python3 - "$bundle/fdiv_cases.rs" "$work/validated" <<'PY'
from pathlib import Path
import re
import sys

names = re.findall(r'name: "([a-z0-9-]+)"', Path(sys.argv[1]).read_text())
directory = Path(sys.argv[2])
assert len(names) == len(set(names)) and names
for variant in ('base', 'candidate'):
    assert {p.stem for p in (directory / variant).glob('*.dxil')} == set(names)
entries = ['const SHADERS: &[(&str, &[u8], &[u8])] = &[']
for name in names:
    entries.append(f'    ("{name}", include_bytes!("base/{name}.dxil"), include_bytes!("candidate/{name}.dxil")),')
entries.append('];')
(directory / 'fixtures.rs').write_text('\n'.join(entries) + '\n')
PY

if ! (
    cd "$work/base"
    export CARGO_TARGET_DIR="$windows_target" LARP_FDIV_VALIDATED_DIR="$work/validated"
    "$cargo_cmd" test --locked -j "$jobs" --target "$target" -p larp-shader --lib \
        --no-run --message-format=json
) > "$work/windows.jsonl" 2> "$work/windows.log"; then
    tail -30 "$work/windows.log"
    jq -r 'select(.reason=="compiler-message" and .message.level=="error") | .message.rendered' "$work/windows.jsonl"
    exit 1
fi
exe=$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test) | .executable' "$work/windows.jsonl")
cp "$exe" "$output/fdiv-readback-pass2.exe"
(
    cd "$output"
    sha256sum fdiv-readback-pass2.exe > fdiv-readback-pass2.sha256
)
printf 'FDiv executable %s/fdiv-readback-pass2.exe\n' "$output"
