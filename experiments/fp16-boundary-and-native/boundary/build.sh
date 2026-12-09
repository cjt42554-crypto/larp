#!/usr/bin/env bash
set -euo pipefail
study="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
variant="${1:?expected base or candidate}"
case "$variant" in base|candidate) ;; *) exit 2;; esac
mingw_cc="${HALF_BOUNDARY_MINGW_CC:-x86_64-w64-mingw32-gcc-posix}"
export CARGO_TARGET_DIR="$study/target-$variant"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw_cc"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
if [[ -n "${HALF_BOUNDARY_SYSROOT:-}" ]]; then
    CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS+=" --sysroot=$HALF_BOUNDARY_SYSROOT"
fi
export CC_x86_64_pc_windows_gnu="$mingw_cc"
export AR_x86_64_pc_windows_gnu="${HALF_BOUNDARY_MINGW_AR:-x86_64-w64-mingw32-ar}"
cd "$study/src-$variant"
cargo +1.99.1 test --locked -j 2 --target x86_64-pc-windows-gnu \
    -p larp-shader --lib --no-run --message-format=json > "$study/build-$variant.jsonl"
jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .executable!=null) | .executable' \
    "$study/build-$variant.jsonl" > "$study/exe-$variant.txt"
