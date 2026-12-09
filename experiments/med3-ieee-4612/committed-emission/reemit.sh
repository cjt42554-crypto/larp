#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

kit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?usage: reemit.sh LARP_CLONE NEW_SCRATCH}")"
scratch="$(realpath -m "${2:?usage: reemit.sh LARP_CLONE NEW_SCRATCH}")"
revision=fa1f26aed04d583bda40569ad671839b5c8ba22e
mingw="${MED3_MINGW:?set MED3_MINGW to the MinGW-w64 POSIX bin directory}"
wine="${MED3_WINE:?set MED3_WINE to the Wine executable}"
export WINEPREFIX="${MED3_WINEPREFIX:?set MED3_WINEPREFIX to an initialized prefix}"
mingw="$(realpath "$mingw")"
wine="$(realpath "$wine")"

git -C "$repo" cat-file -e "$revision^{commit}"
mkdir -- "$scratch"
source="$scratch/checkout"
mkdir -- "$source"
git -C "$repo" archive "$revision" | tar -xf - -C "$source"
lower=crates/larp-shader/src/emit/lower.rs
git -C "$repo" show "$revision:$lower" | cmp - "$source/$lower"
(
    cd "$source"
    printf '%s  %s\n' 06aec56ef84368cbcadda861661c587631e7173c9aace2cfba55040594c49a0b "$lower" |
        sha256sum --check --status
)
cp -- "$kit/inputs/programs.tsv" "$kit/inputs/vectors.tsv" "$scratch/"
tests="$source/crates/larp-shader/src/emit/buffer_tests"
install -D -m 644 "$kit/probe.rs" "$tests/gpu/med3_mode_probe.rs"
python3 - "$tests.rs" <<'PY'
from pathlib import Path
import sys

test = Path(sys.argv[1])
source = test.read_text()
anchor = "mod gpu {"
assert source.count(anchor) == 1
test.write_text(source.replace(anchor, anchor + "\n    mod med3_mode_probe;", 1))
PY

export PATH="$mingw:$PATH"
export CARGO_TARGET_DIR="$scratch/target" CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
export CC_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-gcc-posix"
export CXX_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-g++-posix"
export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="${MED3_SYSROOT:+--sysroot=$MED3_SYSROOT }-Clink-arg=-static -Clink-arg=-luuid"
(
    cd "$source"
    cargo +1.99.1 test --locked --no-run --target x86_64-pc-windows-gnu -p larp-shader --lib \
        -j "${MED3_JOBS:-2}" --message-format=json
) >"$scratch/build.jsonl"
binary="$(jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_shader"
                         and .profile.test and .executable != null) | .executable' "$scratch/build.jsonl")"

cd "$scratch"
export MED3_COMPILE_ONLY=1 MED3_PROBE_DIR=. WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
unset DISPLAY WAYLAND_DISPLAY LARP_SHADER_OPT LARP_SHADER_LOOP_LIMIT LARP_MESH_EDGE_FLAGS LARP_LOOP_REPORT
for config in 'amd 0 1002:13c0' 'nv 0 10de:2d59' 'nv 4 10de:2d59'; do
    read -r device mask pci <<<"$config"
    for wave in 32 64; do
        export LARP_HOST_FLOAT="$mask" MED3_PROBE_FLOAT="$mask"
        export MED3_PROBE_PCI="$pci" MED3_PROBE_WAVE="$wave" MED3_PROBE_OUTPUT="$device-$mask-$wave-emit"
        timeout 45s "$wine" "$binary" --ignored --nocapture --test-threads=1 probe_med3_modes \
            >"$MED3_PROBE_OUTPUT.log" 2>&1
        rg -q 'test result: ok\. 1 passed;' "$MED3_PROBE_OUTPUT.log"
        if rg -q 'DEVICE |Found device:' "$MED3_PROBE_OUTPUT.log"; then
            printf 'Unexpected device initialization in %s\n' "$MED3_PROBE_OUTPUT.log" >&2
            exit 1
        fi
    done
done

comparison=(python3 "$kit/compare.py" "$scratch" "$kit/frozen-signatures.tsv")
if [[ -n "${MED3_FROZEN_DIR:-}" ]]; then comparison+=(--frozen "$MED3_FROZEN_DIR"); fi
if [[ -n "${MED3_DXV:-}" ]]; then comparison+=(--dxv "$MED3_DXV"); fi
"${comparison[@]}" >"$scratch/comparison.tsv"
