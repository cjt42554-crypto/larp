#!/usr/bin/env bash
set -euo pipefail

lab="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
variant="${1:?base or candidate}"
case "$variant" in base|candidate) ;; *) exit 2 ;; esac
export PATH="${HEAP_FIT_RUSTUP_BIN:-$HOME/.cargo/bin}:$PATH"
export CARGO_TARGET_DIR="$lab/target-$variant" CARGO_INCREMENTAL=0 CARGO_PROFILE_RELEASE_DEBUG=0
export CC_x86_64_pc_windows_gnu="${HEAP_FIT_MINGW_CC:-x86_64-w64-mingw32-gcc-posix}"
export CXX_x86_64_pc_windows_gnu="${HEAP_FIT_MINGW_CXX:-x86_64-w64-mingw32-g++-posix}"
export AR_x86_64_pc_windows_gnu="${HEAP_FIT_MINGW_AR:-x86_64-w64-mingw32-ar}"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$CC_x86_64_pc_windows_gnu"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
if [[ -n "${HEAP_FIT_SYSROOT:-}" ]]; then
    CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS+=" --sysroot=$HEAP_FIT_SYSROOT"
fi
cd "$lab/src-$variant"
cargo +1.99.1 test --release --locked --no-run --target x86_64-pc-windows-gnu -j 3 \
    -p larp-gpu --lib --message-format=json > "$lab/build-$variant.jsonl"
jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_gpu" and .executable!=null) | .executable' \
    "$lab/build-$variant.jsonl" > "$lab/exe-$variant.txt"
